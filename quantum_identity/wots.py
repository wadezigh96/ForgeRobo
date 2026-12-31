"""Hash-based one-time signatures (WOTS) over Keccak-256 — quantum-ready identity.

Why not Ed25519/secp256k1: Shor's algorithm breaks elliptic-curve
signatures outright once a cryptographically relevant quantum computer
exists. A hash-based scheme's security rests only on Keccak-256
preimage resistance; Grover gives at most a quadratic speedup, so a
256-bit hash keeps ~128-bit post-quantum security. No new hardness
assumption, no curve, stdlib only.

WOTS parameters: w=16 (4-bit digits), n=32 bytes.
  len1 = 64 message digits, len2 = 3 checksum digits, len = 67 chains.
Each chain is hashed up to w-1=15 times. The public key is compressed
to one 32-byte root: keccak256(concat of chain ends).

ONE-TIME means one-time: signing two different messages with the same
key reveals enough chain positions to forge. This module enforces it:
  * WotsKey.sign() raises on a second call, whatever the message.
  * QuantumIdentityRegistry consumes each registered root exactly once;
    a replayed signature (same root, same or different message) is
    rejected, and roots are never reusable after consumption/revocation.
  * QuantumSigner derives sequential keys from one master seed and
    pre-registers a batch of roots, so rotation is automatic: every
    signature uses a fresh key, the next root is already pinned.

Honest limits: prototype, not audited; pure-Python Keccak is slow
(~67*15 hashes per keygen/sign/verify); master-seed compromise
compromises all future keys; state must be persisted: QuantumSigner(state_path=...) burns each leaf
to disk (fsync) before releasing its signature, and the registry
exposes export/import of consumed roots. Whole-disk snapshot rollback
can still rewind both — production needs a hardware monotonic counter.
This is the same family as NIST-standardised hash-based signatures
(XMSS/SPHINCS+); it is not itself a NIST parameter set.
"""
from __future__ import annotations

import secrets

from .keccak import keccak256

W = 16
N = 32
LEN1 = 64          # 256 bits / 4 bits per digit
LEN2 = 3           # checksum digits: floor(log16(64*15))+1
LEN = LEN1 + LEN2  # 67 chains
_DOMAIN = b"forgerobo-wots-v1"


def _digits(digest: bytes) -> list[int]:
    msg = []
    for byte in digest:
        msg.append(byte >> 4)
        msg.append(byte & 0x0F)
    checksum = sum((W - 1) - d for d in msg)
    chk = [(checksum >> (4 * (LEN2 - 1 - i))) & 0x0F for i in range(LEN2)]
    return msg + chk


def _chain(value: bytes, steps: int) -> bytes:
    for _ in range(steps):
        value = keccak256(value)
    return value


def _secret_chain_start(seed: bytes, index: int) -> bytes:
    return keccak256(_DOMAIN + b"/sk/" + seed + index.to_bytes(2, "big"))


class WotsKey:
    """One WOTS keypair. sign() works exactly once."""

    def __init__(self, seed: bytes | None = None):
        if seed is None:
            seed = secrets.token_bytes(32)
        if not isinstance(seed, (bytes, bytearray)) or len(seed) < 32:
            raise ValueError("WOTS seed must be at least 32 bytes")
        self._seed = bytes(seed)
        self._used = False
        ends = b"".join(
            _chain(_secret_chain_start(self._seed, i), W - 1) for i in range(LEN))
        self.public_root: bytes = keccak256(_DOMAIN + b"/pk/" + ends)

    @property
    def used(self) -> bool:
        return self._used

    def sign(self, message: bytes) -> list[bytes]:
        if self._used:
            raise RuntimeError(
                "WOTS key already used: signing twice with one key is "
                "forgeable. Derive/rotate to a fresh key.")
        if not isinstance(message, (bytes, bytearray)):
            raise TypeError("message must be bytes")
        self._used = True  # burn before signing: a crash must not allow reuse
        digits = _digits(keccak256(_DOMAIN + b"/msg/" + bytes(message)))
        return [_chain(_secret_chain_start(self._seed, i), digits[i])
                for i in range(LEN)]


def wots_verify(public_root: bytes, message: bytes, signature) -> bool:
    """Verify a WOTS signature against a pinned 32-byte public root."""
    if not isinstance(public_root, (bytes, bytearray)) or len(public_root) != 32:
        return False
    if not isinstance(message, (bytes, bytearray)):
        return False
    if not isinstance(signature, (list, tuple)) or len(signature) != LEN:
        return False
    if any(not isinstance(s, (bytes, bytearray)) or len(s) != N for s in signature):
        return False
    digits = _digits(keccak256(_DOMAIN + b"/msg/" + bytes(message)))
    ends = b"".join(_chain(bytes(signature[i]), (W - 1) - digits[i])
                    for i in range(LEN))
    import hmac
    return hmac.compare_digest(
        keccak256(_DOMAIN + b"/pk/" + ends), bytes(public_root))


def signature_to_hex(signature: list[bytes]) -> str:
    return b"".join(signature).hex()


def signature_from_hex(text: str) -> list[bytes]:
    raw = bytes.fromhex(text)
    if len(raw) != LEN * N:
        raise ValueError(f"signature must be {LEN * N} bytes")
    return [raw[i * N:(i + 1) * N] for i in range(LEN)]


class QuantumSigner:
    """Sequential WOTS keys from one master seed (XMSS-style leaf rotation).

    Pre-register `roots(count)` with the registry, then sign() consumes
    leaves in order. The master seed never leaves the signer.
    """

    def __init__(self, master_seed: bytes | None = None,
                 state_path: str | None = None):
        if master_seed is None:
            master_seed = secrets.token_bytes(32)
        if not isinstance(master_seed, (bytes, bytearray)) or len(master_seed) < 32:
            raise ValueError("master seed must be at least 32 bytes")
        self._master = bytes(master_seed)
        self._state_path = state_path
        self._next = 0
        if state_path:
            # Crash-safe monotonic leaf counter: a restarted signer
            # resumes after the last burned leaf, never reuses one.
            # (Snapshot rollback of the whole disk can still rewind
            # this file — documented in THREAT_MODEL.md; production
            # needs a monotonic counter in secure hardware.)
            try:
                with open(state_path, encoding="utf-8") as fh:
                    self._next = int(fh.read().strip())
            except FileNotFoundError:
                pass
            if self._next < 0:
                raise ValueError("corrupt signer state: negative leaf index")
        self._cache: dict[int, WotsKey] = {}

    def _key(self, index: int) -> WotsKey:
        if index not in self._cache:
            seed = keccak256(_DOMAIN + b"/leaf/" + self._master
                             + index.to_bytes(8, "big"))
            self._cache[index] = WotsKey(seed)
        return self._cache[index]

    def roots(self, start: int, count: int) -> list[bytes]:
        if start < 0 or count < 1 or count > 1024:
            raise ValueError("roots(start>=0, 1<=count<=1024)")
        return [self._key(i).public_root for i in range(start, start + count)]

    @property
    def next_index(self) -> int:
        return self._next

    def sign(self, message: bytes) -> tuple[int, bytes, list[bytes]]:
        """Returns (leaf_index, public_root, signature); burns the leaf."""
        index = self._next
        key = self._key(index)
        self._next += 1
        if self._state_path:
            # Burn-before-release: persist the advanced counter (fsync)
            # BEFORE the signature exists outside this call, so a crash
            # mid-sign wastes a leaf instead of reusing it.
            import os
            tmp = self._state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(str(self._next))
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self._state_path)
        signature = key.sign(message)
        self._cache.pop(index, None)
        return index, key.public_root, signature


class QuantumIdentityRegistry:
    """Pins WOTS public roots per identity; each root verifies exactly once.

    This is the anti-replay / anti-reuse half: even a valid signature is
    rejected the second time its root is presented, for any message.
    """

    def __init__(self):
        self._roots: dict[str, dict[bytes, str]] = {}  # id -> root -> state

    def register_roots(self, identity_id: str, roots: list[bytes]) -> int:
        if not isinstance(identity_id, str) or not identity_id:
            raise ValueError("identity_id must be a non-empty string")
        book = self._roots.setdefault(identity_id, {})
        added = 0
        for root in roots:
            if not isinstance(root, (bytes, bytearray)) or len(root) != 32:
                raise ValueError("each root must be 32 bytes")
            root = bytes(root)
            if root in book:
                raise ValueError("root already registered (roots are never reused)")
            book[root] = "fresh"
            added += 1
        return added

    def verify_and_consume(self, identity_id: str, root: bytes,
                           message: bytes, signature) -> bool:
        book = self._roots.get(identity_id)
        if not book or not isinstance(root, (bytes, bytearray)):
            return False
        root = bytes(root)
        if book.get(root) != "fresh":
            return False  # unknown, consumed (replay/reuse), or revoked
        if not wots_verify(root, message, signature):
            return False  # failed attempts do not burn the root
        book[root] = "consumed"
        return True

    def revoke(self, identity_id: str) -> None:
        for root in self._roots.get(identity_id, {}):
            if self._roots[identity_id][root] == "fresh":
                self._roots[identity_id][root] = "revoked"

    def fresh_count(self, identity_id: str) -> int:
        return sum(1 for s in self._roots.get(identity_id, {}).values()
                   if s == "fresh")

    def export_state(self) -> dict:
        """Persist this or a restart could re-accept consumed roots."""
        return {iid: {root.hex(): state for root, state in book.items()}
                for iid, book in self._roots.items()}

    def import_state(self, state: dict) -> None:
        self._roots = {
            iid: {bytes.fromhex(root): s for root, s in book.items()}
            for iid, book in state.items()}
