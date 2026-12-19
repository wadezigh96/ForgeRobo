"""Exportable chain proof: offline third-party verification.

A proof bundle is plain JSON: the public identity record, an optional
signed checkpoint anchor, the episodes after it (or from genesis), later
checkpoints, and the head hash. It never contains secret material.

Offline verification needs two things obtained *outside* the bundle,
which is the whole point — a bundle that carries its own trust root
proves nothing, because an attacker can fabricate a self-consistent
identity + chain:

1. ``trusted_identity``: the public identity record pinned from the
   registry (``IdentityRegistry.export_identity``). In production this
   carries Ed25519 public keys; here it carries key fingerprints.
2. ``verification_keys``: key material per version. PROTOTYPE CAVEAT:
   HMAC verification needs the shared secret, so in this prototype the
   verifier must receive it through a trusted channel and the fingerprint
   check binds it to the registered identity. With Ed25519 only the
   public key from (1) is needed and this caveat disappears.

Optionally pass a ``policy`` template; spend is then recomputed from
scratch (per-task + daily + per-category, seeded from the checkpoint
anchor) instead of trusting totals claimed in the bundle. Without a
policy template the result is cryptographic-only and says so via
``policy_checked=False``.
"""

from __future__ import annotations

import hmac
import json
from dataclasses import dataclass, field
from pathlib import Path

from .identity import IdentityRegistry, fingerprint_for, is_safe_id, sign
from .memory import (GENESIS_HASH, Checkpoint, Episode, MemoryChain,
                     checkpoint_hash, episode_hash)
from .policy import SpendingPolicy
from .validator import Validator

PROOF_FORMAT = "robopassport-proof"
PROOF_VERSION = 1
MAX_BUNDLE_BYTES = 5_000_000
MAX_BUNDLE_EPISODES = 100_000
_BUNDLE_KEYS = {"format", "version", "identity", "policy", "anchor_checkpoint",
                "episodes", "checkpoints", "episode_count", "head_hash"}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass
class ProofResult:
    valid: bool
    reasons: list[str] = field(default_factory=list)
    episodes_checked: int = 0
    checkpoints_checked: int = 0
    head_hash: str = GENESIS_HASH
    anchored_from_seq: int = 0
    total_spend_by_category: dict[str, int] = field(default_factory=dict)
    policy_checked: bool = False


def export_proof(chain: MemoryChain, registry: IdentityRegistry,
                 policy: SpendingPolicy | None = None,
                 from_checkpoint: Checkpoint | None = None) -> dict:
    """Build a JSON-serializable proof bundle for ``chain``.

    With ``from_checkpoint`` only episodes after that checkpoint are
    included and the checkpoint becomes the signed anchor; without it
    the bundle covers the chain from genesis.
    """
    if not chain.verify_local(registry):
        raise ValueError("refusing to export a chain that does not verify locally")
    if policy is not None:
        identity = registry.get(chain.robot_id)
        if identity is None or policy.owner_id != identity.owner_id:
            raise ValueError("policy owner does not match identity owner")
    if from_checkpoint is None and not chain.head_seq:
        raise ValueError("refusing to export an empty proof (no episodes, no anchor)")
    all_episodes = chain.episodes
    all_checkpoints = chain.checkpoints
    if from_checkpoint is not None:
        if from_checkpoint.robot_id != chain.robot_id:
            raise ValueError("checkpoint belongs to a different robot")
        if from_checkpoint not in all_checkpoints:
            raise ValueError("checkpoint is not part of this chain")
        episodes = [e for e in all_episodes if e.seq > from_checkpoint.upto_seq]
        checkpoints = [c for c in all_checkpoints
                       if c.upto_seq > from_checkpoint.upto_seq]
    else:
        episodes = all_episodes
        checkpoints = all_checkpoints
    bundle = {
        "format": PROOF_FORMAT,
        "version": PROOF_VERSION,
        "identity": registry.export_identity(chain.robot_id),
        "policy": policy.snapshot_limits() if policy is not None else None,
        "anchor_checkpoint": from_checkpoint.to_dict() if from_checkpoint else None,
        "episodes": [e.to_dict() for e in episodes],
        "checkpoints": [c.to_dict() for c in checkpoints],
        "episode_count": len(episodes),
        "head_hash": chain.head_hash,
    }
    # Belt-and-braces: a bundle must be serializable and secret-free.
    json.dumps(bundle, allow_nan=False)
    return bundle


def write_proof_file(bundle: dict, path) -> Path:
    path = Path(path)
    try:
        text = json.dumps(bundle, indent=2, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError(f"proof bundle is not JSON-serializable: {exc}") from exc
    path.write_text(text + "\n", encoding="utf-8")
    return path


def load_proof_file(path) -> dict:
    raw = Path(path).read_bytes()
    if len(raw) > MAX_BUNDLE_BYTES:
        raise ValueError("proof bundle too large")

    def _no_duplicates(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"duplicate JSON key in proof bundle: {key!r}")
            obj[key] = value
        return obj

    def _no_constants(name):
        raise ValueError(f"non-JSON constant in proof bundle: {name}")

    try:
        bundle = json.loads(raw.decode("utf-8"),
                            object_pairs_hook=_no_duplicates,
                            parse_constant=_no_constants)
    except (UnicodeDecodeError, RecursionError) as exc:
        raise ValueError(f"proof bundle is not valid JSON: {exc}") from exc
    if not isinstance(bundle, dict):
        raise ValueError("proof bundle must be a JSON object")
    return bundle


def verify_proof(bundle, trusted_identity: dict, verification_keys: dict,
                 policy: SpendingPolicy | None = None,
                 allow_revoked_historical: bool = False) -> ProofResult:
    reasons: list[str] = []
    result = ProofResult(valid=False)

    def fail(reason: str) -> ProofResult:
        reasons.append(reason)
        result.reasons = reasons
        result.valid = False
        return result

    if not isinstance(bundle, dict):
        return fail("bundle is not a JSON object")
    if set(bundle) != _BUNDLE_KEYS:
        return fail("bundle must contain exactly the proof fields")
    if bundle.get("format") != PROOF_FORMAT or not _is_int(bundle.get("version")) \
            or bundle.get("version") != PROOF_VERSION:
        return fail("unknown proof format/version")
    if not isinstance(allow_revoked_historical, bool):
        return fail("allow_revoked_historical must be a bool")
    if not isinstance(trusted_identity, dict):
        return fail("trusted_identity must be the pinned public identity record")
    robot_id = trusted_identity.get("robot_id")
    owner_id = trusted_identity.get("owner_id")
    trusted_fps = trusted_identity.get("fingerprints")
    if not is_safe_id(robot_id) or not is_safe_id(owner_id):
        return fail("trusted identity has no safe robot_id/owner_id")
    if not isinstance(trusted_fps, dict) or not trusted_fps or not all(
            isinstance(v, str) and isinstance(fp, str)
            and fp.startswith(f"{robot_id}:v{v}:")
            for v, fp in trusted_fps.items()):
        return fail("trusted identity fingerprints are malformed")
    if not isinstance(trusted_identity.get("revoked", False), bool):
        return fail("trusted identity revoked flag is malformed")
    if trusted_identity.get("revoked") and not allow_revoked_historical:
        return fail("identity is revoked (pass allow_revoked_historical=True "
                    "only to audit pre-revocation history)")

    bundle_identity = bundle.get("identity")
    if not isinstance(bundle_identity, dict):
        return fail("bundle identity is malformed")
    if bundle_identity.get("robot_id") != robot_id \
            or bundle_identity.get("owner_id") != owner_id:
        return fail("bundle identity does not match trusted identity")
    if not _is_int(bundle_identity.get("current_key_version", 1)) \
            or not isinstance(bundle_identity.get("revoked", False), bool):
        return fail("bundle identity is malformed")
    bundle_fps = bundle_identity.get("fingerprints")
    if not isinstance(bundle_fps, dict) or not bundle_fps:
        return fail("bundle identity fingerprints are missing")
    for version, fp in bundle_fps.items():
        if trusted_fps.get(str(version)) != fp:
            return fail(f"bundle fingerprint for key v{version} does not match "
                        "trusted identity (fabricated identity?)")

    if not isinstance(verification_keys, dict):
        return fail("verification_keys must map key version -> bytes")
    keys: dict[int, bytes] = {}
    for version, key in verification_keys.items():
        if not _is_int(version) or not (1 <= version <= 10_000):
            return fail(f"invalid verification key version: {version!r}")
        version_int = version
        if not isinstance(key, (bytes, bytearray)) or len(key) < 16:
            return fail("verification keys must be at least 16 bytes")
        # Bind supplied key material to the pinned registered identity.
        if trusted_fps.get(str(version_int)) != fingerprint_for(robot_id, version_int, bytes(key)):
            return fail(f"verification key v{version_int} does not match the "
                        "registered fingerprint")
        keys[version_int] = bytes(key)

    def sig_ok(payload: bytes, signature: str, key_version: int) -> bool:
        key = keys.get(key_version)
        return key is not None and hmac.compare_digest(sign(key, payload), signature)

    # Anchor checkpoint (partial proof) or genesis (full proof).
    anchor = None
    start_seq = 1
    prev_hash = GENESIS_HASH
    last_day = 0
    prev_cp_hash = GENESIS_HASH
    if bundle.get("anchor_checkpoint") is not None:
        try:
            anchor = Checkpoint.from_dict(bundle["anchor_checkpoint"])
        except (ValueError, TypeError) as exc:
            return fail(f"invalid anchor checkpoint: {exc}")
        if anchor.robot_id != robot_id:
            return fail("anchor checkpoint belongs to a different robot")
        if not sig_ok(anchor.signing_payload(), anchor.signature, anchor.key_version):
            return fail("anchor checkpoint signature does not verify")
        start_seq = anchor.upto_seq + 1
        prev_hash = anchor.head_hash
        last_day = anchor.day
        prev_cp_hash = checkpoint_hash(anchor)
        result.anchored_from_seq = anchor.upto_seq
        result.checkpoints_checked += 1

    bundle_policy = bundle.get("policy")
    if bundle_policy is not None and (
            not isinstance(bundle_policy, dict)
            or set(bundle_policy) != {"owner_id", "per_task_limit",
                                      "daily_limit", "category_daily_limits"}
            or bundle_policy.get("owner_id") != owner_id):
        return fail("bundle policy snapshot is malformed")
    # Note: the bundle policy snapshot is unsigned, informational only.
    # The verifier-supplied policy is the authority for recomputation
    # (it may legitimately be stricter than the export-time snapshot);
    # never trust limits claimed inside the bundle itself.

    raw_episodes = bundle.get("episodes")
    if not isinstance(raw_episodes, list) or len(raw_episodes) > MAX_BUNDLE_EPISODES:
        return fail("episodes must be a bounded list")
    if not _is_int(bundle.get("episode_count")) \
            or bundle.get("episode_count") != len(raw_episodes):
        return fail("episode_count does not match episodes list")
    if anchor is None and not raw_episodes:
        return fail("proof contains no episodes and no anchor checkpoint")

    episodes: list[Episode] = []
    seen_ids, seen_nonces, seen_tasks = set(), set(), set()
    totals: dict[str, int] = {}
    for offset, raw in enumerate(raw_episodes):
        try:
            ep = Episode.from_dict(raw)
        except (ValueError, TypeError) as exc:
            return fail(f"episode {offset}: {exc}")
        if ep.robot_id != robot_id:
            return fail(f"episode {ep.episode_id}: belongs to a different robot")
        if ep.seq != start_seq + offset:
            return fail(f"episode {ep.episode_id}: sequence gap/fork "
                        f"(expected {start_seq + offset}, got {ep.seq})")
        if ep.prev_hash != prev_hash:
            return fail(f"episode {ep.episode_id}: prev_hash breaks the chain")
        if ep.day < last_day:
            return fail(f"episode {ep.episode_id}: day goes backwards")
        if ep.episode_id in seen_ids or ep.nonce in seen_nonces or ep.task_id in seen_tasks:
            return fail(f"episode {ep.episode_id}: duplicate id/nonce/task (replay)")
        if not sig_ok(ep.signing_payload(), ep.signature, ep.key_version):
            return fail(f"episode {ep.episode_id}: signature does not verify "
                        f"under key v{ep.key_version}")
        if not Validator.outcome_consistent(ep):
            return fail(f"episode {ep.episode_id}: outcome inconsistent with instruction/sensors")
        seen_ids.add(ep.episode_id)
        seen_nonces.add(ep.nonce)
        seen_tasks.add(ep.task_id)
        totals[ep.category] = totals.get(ep.category, 0) + ep.spend_units
        prev_hash = episode_hash(ep)
        last_day = ep.day
        episodes.append(ep)
    result.episodes_checked = len(episodes)
    result.total_spend_by_category = totals
    result.head_hash = prev_hash
    if bundle.get("head_hash") != prev_hash:
        return fail("bundle head_hash does not match recomputed chain head")

    # Later checkpoints: linkage, signature, head + spend recomputation.
    raw_checkpoints = bundle.get("checkpoints")
    if not isinstance(raw_checkpoints, list) \
            or len(raw_checkpoints) > len(raw_episodes):
        # Each bundled checkpoint anchors a bundled episode; more
        # checkpoints than episodes is never produced by export_proof
        # and only serves to waste verifier time.
        return fail("checkpoints must be a list no longer than episodes")
    checkpoints: list[Checkpoint] = []
    for raw in raw_checkpoints:
        try:
            checkpoints.append(Checkpoint.from_dict(raw))
        except (ValueError, TypeError) as exc:
            return fail(f"invalid checkpoint: {exc}")
    # Expected spend per checkpoint via one sweep over episodes
    # (recomputing from scratch per checkpoint was quadratic).
    totals_by_day: dict[int, dict[str, int]] = {}
    if anchor is not None:
        totals_by_day[anchor.day] = dict(anchor.spent_by_category)
    expected_spend: dict[int, dict[str, int]] = {}
    pointer = 0
    for cp in sorted(checkpoints, key=lambda c: c.upto_seq):
        while pointer < len(episodes) and episodes[pointer].seq <= cp.upto_seq:
            ep = episodes[pointer]
            day_totals = totals_by_day.setdefault(ep.day, {})
            day_totals[ep.category] = day_totals.get(ep.category, 0) + ep.spend_units
            pointer += 1
        expected_spend[id(cp)] = dict(totals_by_day.get(cp.day, {}))
    by_seq = {ep.seq: ep for ep in episodes}
    prev_cp_seq = anchor.upto_seq if anchor is not None else 0
    prev_cp_day = anchor.day if anchor is not None else 0
    for cp in checkpoints:
        if cp.robot_id != robot_id:
            return fail("checkpoint belongs to a different robot")
        if cp.prev_checkpoint_hash != prev_cp_hash:
            return fail(f"checkpoint at seq {cp.upto_seq}: does not extend checkpoint chain")
        if cp.upto_seq <= prev_cp_seq or cp.day < prev_cp_day:
            return fail(f"checkpoint at seq {cp.upto_seq}: sequence/day goes backwards")
        prev_cp_seq, prev_cp_day = cp.upto_seq, cp.day
        if cp.upto_seq not in by_seq:
            return fail(f"checkpoint at seq {cp.upto_seq}: outside bundled episodes")
        if episode_hash(by_seq[cp.upto_seq]) != cp.head_hash:
            return fail(f"checkpoint at seq {cp.upto_seq}: head_hash mismatch")
        if cp.day != by_seq[cp.upto_seq].day:
            return fail(f"checkpoint at seq {cp.upto_seq}: day does not match anchored episode")
        if not sig_ok(cp.signing_payload(), cp.signature, cp.key_version):
            return fail(f"checkpoint at seq {cp.upto_seq}: signature does not verify")
        by_category = expected_spend[id(cp)]
        if by_category != cp.spent_by_category or sum(by_category.values()) != cp.spent_today:
            return fail(f"checkpoint at seq {cp.upto_seq}: spent totals do not recompute")
        prev_cp_hash = checkpoint_hash(cp)
        result.checkpoints_checked += 1

    # Policy recomputation from scratch (never trust bundle totals).
    if policy is not None:
        if policy.owner_id != owner_id:
            return fail("policy owner does not match trusted identity owner")
        fresh = SpendingPolicy(policy.owner_id, policy.per_task_limit,
                               policy.daily_limit,
                               category_daily_limits=policy.category_daily_limits)
        try:
            if anchor is not None:
                fresh.restore_day_spent(anchor.day, anchor.spent_today,
                                        dict(anchor.spent_by_category))
        except ValueError as exc:
            return fail(f"anchor spend does not restore into policy: {exc}")
        for ep in episodes:
            ok, why = fresh.charge(ep.spend_units, ep.day, ep.category)
            if not ok:
                return fail(f"episode {ep.episode_id}: policy recomputation failed: {why}")
        result.policy_checked = True

    result.valid = True
    result.reasons = reasons
    return result


def verify_proof_file(path, trusted_identity: dict, verification_keys: dict,
                      policy: SpendingPolicy | None = None,
                      allow_revoked_historical: bool = False) -> ProofResult:
    return verify_proof(load_proof_file(path), trusted_identity,
                        verification_keys, policy=policy,
                        allow_revoked_historical=allow_revoked_historical)
