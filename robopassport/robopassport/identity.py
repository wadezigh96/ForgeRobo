"""Robot identity registry: register, rotate, revoke, verify.

Prototype authentication is HMAC-SHA256 over canonical JSON. In production
the robot would hold an Ed25519 private key in a secure element / TEE and
validators would verify signatures against the registered public key; the
registry interface (register / rotate / revoke / verify) stays the same.

Key-rotation semantics (explicit, fail-closed):

* Live validation accepts only the *current* key version. Rotating a key
  therefore stops a compromised old key from signing new episodes that
  extend the chain; an unsubmitted episode signed with a stale version is
  rejected with a named reason, not silently accepted.
* Historical verification (``verify_historical``) checks a signature
  against the key version recorded in the episode. It exists so an
  already-accepted chain that spans a rotation can still be audited
  offline. It must never be used to accept new work.
* Revocation is a tombstone: a revoked ``robot_id`` can never be
  re-registered, rotated, or used to sign again. A replacement robot gets
  a new id, so history can never be quietly rebound to a fresh key.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass, field

MIN_SECRET_BYTES = 16
MAX_ID_CHARS = 128
# IDs are printed in logs/results and compared across robots; restrict
# them to a safe, unambiguous charset (no whitespace, control chars, or
# look-alike padding that could spoof another identity in a log line).
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
_REDACTED_SECRET = b"redacted-redacted!"  # >= MIN_SECRET_BYTES, never a real key


def is_safe_id(value) -> bool:
    return (isinstance(value, str) and 0 < len(value) <= MAX_ID_CHARS
            and _SAFE_ID.match(value) is not None)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def sign(secret: bytes, payload: bytes) -> str:
    if not isinstance(secret, (bytes, bytearray)) or not isinstance(payload, (bytes, bytearray)):
        raise TypeError("secret and payload must be bytes")
    return hmac.new(bytes(secret), bytes(payload), hashlib.sha256).hexdigest()


def fingerprint_for(robot_id: str, key_version: int, secret: bytes) -> str:
    digest = hashlib.sha256(secret).hexdigest()
    # 128 bits of digest: a 48-bit prefix was too weak a binding for
    # the offline-verification key check.
    return f"{robot_id}:v{key_version}:{digest[:32]}"


def _check_id(name: str, value) -> None:
    if not is_safe_id(value):
        raise ValueError(
            f"{name} must be 1..{MAX_ID_CHARS} chars from [A-Za-z0-9._:-], "
            "starting alphanumeric")


def _check_secret(secret) -> bytes:
    if not isinstance(secret, (bytes, bytearray)) or len(secret) < MIN_SECRET_BYTES:
        raise ValueError(
            f"secret must be at least {MIN_SECRET_BYTES} bytes; "
            "an empty or short HMAC secret is forgeable by anyone")
    return bytes(secret)


@dataclass
class RobotIdentity:
    robot_id: str
    owner_id: str
    secret: bytes = field(repr=False)
    key_version: int = 1
    revoked: bool = False
    _key_history: dict[int, bytes] = field(default_factory=dict, repr=False)
    _fingerprints: dict[int, str] | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        # Direct construction must not bypass registry invariants
        # (short/forgeable secret, unsafe ids, bogus key version).
        _check_id("robot_id", self.robot_id)
        _check_id("owner_id", self.owner_id)
        if not _is_int(self.key_version) or not (1 <= self.key_version <= 10_000):
            raise ValueError("key_version must be an int in 1..10000")
        if not isinstance(self.revoked, bool):
            raise ValueError("revoked must be a bool")
        self.secret = _check_secret(self.secret)
        if not self._key_history:
            self._key_history = {self.key_version: self.secret}
        else:
            history = {}
            for version, secret in self._key_history.items():
                if not _is_int(version) or not (1 <= version <= 10_000):
                    raise ValueError("key history versions must be ints in 1..10000")
                history[version] = _check_secret(secret)
            if history.get(self.key_version) != self.secret:
                raise ValueError("key history must contain the current secret")
            self._key_history = history

    def snapshot(self) -> "RobotIdentity":
        """Public copy with secret material redacted.

        The registry never hands out its live identity object: a caller
        mutating a returned object (un-revoking, swapping owner/secret)
        must not rewrite registry state, and reading ``.secret`` off a
        returned object must not leak the key. Fingerprints are carried
        over so the snapshot still identifies the registered keys.
        """
        return RobotIdentity(
            robot_id=self.robot_id, owner_id=self.owner_id,
            secret=_REDACTED_SECRET, key_version=self.key_version,
            revoked=self.revoked,
            _key_history={self.key_version: _REDACTED_SECRET},
            _fingerprints=self.fingerprints())

    @property
    def fingerprint(self) -> str:
        """Public, non-secret identifier for the current key version."""
        if self._fingerprints is not None:
            return self._fingerprints[self.key_version]
        return fingerprint_for(self.robot_id, self.key_version, self.secret)

    def fingerprints(self) -> dict[int, str]:
        if self._fingerprints is not None:
            return dict(sorted(self._fingerprints.items()))
        return {v: fingerprint_for(self.robot_id, v, s)
                for v, s in sorted(self._key_history.items())}


class IdentityRegistry:
    def __init__(self) -> None:
        self._robots: dict[str, RobotIdentity] = {}

    def register(self, robot_id: str, owner_id: str, secret: bytes | None = None) -> RobotIdentity:
        _check_id("robot_id", robot_id)
        _check_id("owner_id", owner_id)
        if robot_id in self._robots:
            raise ValueError(f"robot already registered (ids are never reused): {robot_id}")
        identity = RobotIdentity(
            robot_id=robot_id,
            owner_id=owner_id,
            secret=_check_secret(secret) if secret is not None else secrets.token_bytes(32),
        )
        self._robots[robot_id] = identity
        return identity.snapshot()

    def get(self, robot_id: str) -> RobotIdentity | None:
        """Redacted snapshot (see RobotIdentity.snapshot), or None."""
        identity = self._robots.get(robot_id) if isinstance(robot_id, str) else None
        return identity.snapshot() if identity is not None else None

    def is_active(self, robot_id: str) -> bool:
        identity = self.get(robot_id)
        return identity is not None and not identity.revoked

    def rotate_key(self, robot_id: str, owner_id: str, new_secret: bytes | None = None) -> RobotIdentity:
        identity = self._require(robot_id)
        self._require_owner(identity, owner_id)
        if identity.revoked:
            raise ValueError("cannot rotate a revoked identity")
        candidate = _check_secret(new_secret) if new_secret is not None else secrets.token_bytes(32)
        if any(hmac.compare_digest(candidate, old) for old in identity._key_history.values()):
            raise ValueError("new secret must differ from every previous key version")
        identity.secret = candidate
        identity.key_version += 1
        identity._key_history[identity.key_version] = candidate
        identity._fingerprints = None
        return identity.snapshot()

    def revoke(self, robot_id: str, owner_id: str) -> RobotIdentity:
        identity = self._require(robot_id)
        self._require_owner(identity, owner_id)
        identity.revoked = True
        return identity.snapshot()

    def sign_payload(self, robot_id: str, payload: bytes) -> str:
        identity = self._require(robot_id)
        if identity.revoked:
            raise ValueError("revoked identity cannot sign")
        if not isinstance(payload, (bytes, bytearray)):
            raise TypeError("payload must be bytes")
        return sign(identity.secret, bytes(payload))

    def verify(self, robot_id: str, payload: bytes, signature: str,
               key_version: int | None = None) -> bool:
        """Live check: active identity + current key version only."""
        identity = self._robots.get(robot_id) if isinstance(robot_id, str) else None
        if identity is None or identity.revoked or not isinstance(signature, str) or not signature:
            return False
        if not isinstance(payload, (bytes, bytearray)):
            return False
        if key_version is not None and (not _is_int(key_version)
                                        or key_version != identity.key_version):
            return False
        return hmac.compare_digest(sign(identity.secret, payload), signature)

    def verify_historical(self, robot_id: str, payload: bytes, signature: str,
                          key_version: int) -> bool:
        """Audit check against a recorded key version (may be pre-rotation
        or pre-revocation). Never use this to accept new episodes."""
        identity = self._robots.get(robot_id) if isinstance(robot_id, str) else None
        if identity is None or not isinstance(signature, str) or not signature:
            return False
        if not isinstance(payload, (bytes, bytearray)) or not _is_int(key_version):
            return False
        secret = identity._key_history.get(key_version)
        if secret is None:
            return False
        return hmac.compare_digest(sign(secret, payload), signature)

    def export_identity(self, robot_id: str) -> dict:
        """Public identity record a third party can pin out-of-band.

        Contains no secret material. In production this is where the
        Ed25519 public keys would live; in this HMAC prototype the
        fingerprints let an offline verifier confirm that the verification
        key it was handed through a trusted channel is the registered one.
        """
        identity = self._require(robot_id)
        return {
            "robot_id": identity.robot_id,
            "owner_id": identity.owner_id,
            "current_key_version": identity.key_version,
            "revoked": identity.revoked,
            "fingerprints": {str(v): fp for v, fp in identity.fingerprints().items()},
        }

    def export_verification_keys(self, robot_id: str) -> dict[int, bytes]:
        """PROTOTYPE ONLY: HMAC verification needs the shared secret.

        Hand this to an offline verifier only through a trusted channel,
        never inside an exported proof bundle. With Ed25519 this step
        disappears: the public key in ``export_identity`` is enough.
        """
        return dict(self._require(robot_id)._key_history)

    def _require(self, robot_id: str) -> RobotIdentity:
        identity = self._robots.get(robot_id) if isinstance(robot_id, str) else None
        if identity is None:
            raise KeyError(f"unknown robot: {robot_id}")
        return identity

    @staticmethod
    def _require_owner(identity: RobotIdentity, owner_id: str) -> None:
        if identity.owner_id != owner_id:
            raise PermissionError("only the owner can change this identity")
