"""Hash-chained episodic memory for robots, with signed checkpoints.

Each episode binds: sequence number, task category, key version, the
signed task instruction, a compact sensor summary, the execution outcome,
the spend charged against policy, the previous episode hash, and a unique
nonce. Editing any earlier episode breaks every later hash; replaying an
episode reuses its id/nonce/task and is detectable.

Two integrity caveats the code is explicit about:

* A hash chain alone cannot detect editing the *last* episode (nothing
  hashes it yet). Signatures close that hole, which is why
  ``MemoryChain.verify_local(registry)`` verifies every signature, and
  why periodic signed checkpoints anchor the head externally.
* ``seq`` is contiguous from 1. A gap (skipped episode), a fork at the
  same sequence, or a fake genesis (``prev_hash`` = genesis with
  ``seq`` != 1) are all structural/chain errors, not matters of trust.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass, replace

from .policy import KNOWN_CATEGORIES

GENESIS_HASH = "0" * 64
EPISODE_DOMAIN = b"robopassport/episode/v1:"
CHECKPOINT_DOMAIN = b"robopassport/checkpoint/v1:"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
MAX_PAYLOAD_BYTES = 16_384
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
# Node/character budget for nested payload dicts. Per-level caps alone
# (32 entries x depth 4 x 512-char strings) still let a ~16 MB nested
# payload reach canonical serialization before the byte cap fires.
MAX_PAYLOAD_NODES = 1024
MAX_PAYLOAD_CHARS = 8192


def _is_safe_id(value) -> bool:
    return (isinstance(value, str) and 0 < len(value) <= 128
            and _SAFE_ID.match(value) is not None)


def canonical_json(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode()


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass
class Episode:
    episode_id: str
    robot_id: str
    task_id: str
    instruction: dict
    sensor_summary: dict
    outcome: dict
    spend_units: int
    day: int
    nonce: str
    prev_hash: str = GENESIS_HASH
    signature: str = ""
    seq: int = 0
    category: str = "delivery"
    key_version: int = 1

    def unsigned_dict(self) -> dict:
        data = asdict(self)
        data.pop("signature", None)
        return data

    def signing_payload(self) -> bytes:
        # Domain-separated so an episode signature can never be replayed
        # as a checkpoint signature (or vice versa) in another context.
        return EPISODE_DOMAIN + canonical_json(self.unsigned_dict())

    def to_dict(self) -> dict:
        data = asdict(self)
        data["hash"] = episode_hash(self)
        return data

    @classmethod
    def from_dict(cls, data) -> "Episode":
        if not isinstance(data, dict):
            raise ValueError("episode must be a JSON object")
        allowed = {f for f in cls.__dataclass_fields__} | {"hash"}
        if len(data) > len(allowed) or not all(isinstance(k, str) for k in data):
            raise ValueError("episode fields must be a bounded set of string keys")
        unknown = set(data) - allowed
        if unknown:
            raise ValueError(f"unknown episode fields: {sorted(unknown)[:5]}")
        missing = {"episode_id", "robot_id", "task_id", "instruction",
                   "sensor_summary", "outcome", "spend_units", "day",
                   "nonce", "prev_hash", "signature", "seq", "category",
                   "key_version"} - set(data)
        if missing:
            raise ValueError(f"missing episode fields: {sorted(missing)}")
        ep = cls(**{k: data[k] for k in cls.__dataclass_fields__ if k in data})
        errors = episode_structure_errors(ep)
        if errors:
            raise ValueError("; ".join(errors))
        if "hash" in data and data["hash"] != episode_hash(ep):
            raise ValueError("episode hash does not match contents")
        return ep


def episode_hash(episode: Episode) -> str:
    return hashlib.sha256(EPISODE_DOMAIN + canonical_json(episode.unsigned_dict())).hexdigest()


def _json_safe(value, depth: int = 0, budget: list | None = None) -> bool:
    """Bounded JSON value check with a shared node/char budget, so a
    deeply branched payload is rejected during traversal instead of
    after canonical serialization materializes megabytes."""
    if budget is None:
        budget = [MAX_PAYLOAD_NODES, MAX_PAYLOAD_CHARS]
    budget[0] -= 1
    if budget[0] < 0 or depth > 4:
        return False
    if value is None or isinstance(value, bool):
        return True
    if _is_int(value):
        return abs(value) <= 10**12
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, str):
        budget[1] -= len(value)
        return len(value) <= 512 and budget[1] >= 0
    if isinstance(value, list):
        return len(value) <= 32 and all(_json_safe(v, depth + 1, budget) for v in value)
    if isinstance(value, dict):
        if len(value) > 32:
            return False
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > 64:
                return False
            budget[1] -= len(key)
            if budget[1] < 0 or not _json_safe(item, depth + 1, budget):
                return False
        return True
    return False


def episode_structure_errors(episode) -> list[str]:
    """Cheap, total structural validation. Runs before any hashing or
    signature work so malformed input (wrong types, NaN, huge ints,
    oversized payloads) is rejected instead of crashing the validator."""
    errors: list[str] = []
    if not isinstance(episode, Episode):
        return ["not an Episode"]
    for name in ("episode_id", "robot_id", "task_id"):
        if not _is_safe_id(getattr(episode, name)):
            errors.append(f"{name} must be a safe id <=128 chars ([A-Za-z0-9._:-])")
    if not _is_safe_id(episode.nonce) or len(episode.nonce) < 8:
        errors.append("nonce must be a safe id of 8..128 chars")
    if not _is_int(episode.seq) or not (1 <= episode.seq <= 10_000_000):
        errors.append("seq must be an int >= 1")
    if not isinstance(episode.category, str) or episode.category not in KNOWN_CATEGORIES:
        errors.append(f"unknown category: {episode.category!r}")
    if not _is_int(episode.key_version) or not (1 <= episode.key_version <= 10_000):
        errors.append("key_version must be an int >= 1")
    if not _is_int(episode.spend_units) or not (1 <= episode.spend_units <= 10**12):
        errors.append("spend_units must be a positive int")
    if not _is_int(episode.day) or not (0 <= episode.day <= 1_000_000):
        errors.append("day must be a non-negative int")
    if not isinstance(episode.prev_hash, str) or not _HEX64.match(episode.prev_hash):
        errors.append("prev_hash must be 64 lowercase hex chars")
    if not isinstance(episode.signature, str) or not _HEX64.match(episode.signature):
        errors.append("signature must be 64 lowercase hex chars")
    budget = [MAX_PAYLOAD_NODES, MAX_PAYLOAD_CHARS]
    for name in ("instruction", "sensor_summary", "outcome"):
        value = getattr(episode, name)
        if not isinstance(value, dict) or not _json_safe(value, budget=budget):
            errors.append(f"{name} must be a bounded JSON object")
    if not errors:
        try:
            if len(canonical_json(episode.unsigned_dict())) > MAX_PAYLOAD_BYTES:
                errors.append("episode payload too large")
        except (TypeError, ValueError):
            errors.append("episode is not canonically serializable")
    return errors


@dataclass
class Checkpoint:
    """Signed anchor of the chain head at ``upto_seq``.

    Carries the day and that day's cumulative spend (total + per
    category) so a fresh validator can resume from the checkpoint
    without replaying history and without resetting the daily/category
    budgets. Checkpoints themselves hash-chain via
    ``prev_checkpoint_hash``.
    """
    robot_id: str
    upto_seq: int
    head_hash: str
    prev_checkpoint_hash: str = GENESIS_HASH
    day: int = 0
    spent_today: int = 0
    spent_by_category: dict = None
    key_version: int = 1
    signature: str = ""

    def __post_init__(self):
        if self.spent_by_category is None:
            self.spent_by_category = {}

    def unsigned_dict(self) -> dict:
        data = asdict(self)
        data.pop("signature", None)
        return data

    def signing_payload(self) -> bytes:
        return CHECKPOINT_DOMAIN + canonical_json(self.unsigned_dict())

    def to_dict(self) -> dict:
        data = asdict(self)
        data["hash"] = checkpoint_hash(self)
        return data

    @classmethod
    def from_dict(cls, data) -> "Checkpoint":
        if not isinstance(data, dict):
            raise ValueError("checkpoint must be a JSON object")
        allowed = {f for f in cls.__dataclass_fields__} | {"hash"}
        if len(data) > len(allowed) or not all(isinstance(k, str) for k in data):
            raise ValueError("checkpoint fields must be a bounded set of string keys")
        unknown = set(data) - allowed
        if unknown:
            raise ValueError(f"unknown checkpoint fields: {sorted(unknown)[:5]}")
        missing = {"robot_id", "upto_seq", "head_hash", "prev_checkpoint_hash",
                   "day", "spent_today", "spent_by_category", "key_version",
                   "signature"} - set(data)
        if missing:
            raise ValueError(f"missing checkpoint fields: {sorted(missing)}")
        cp = cls(**{k: data[k] for k in cls.__dataclass_fields__ if k in data})
        errors = checkpoint_structure_errors(cp)
        if errors:
            raise ValueError("; ".join(errors))
        if "hash" in data and data["hash"] != checkpoint_hash(cp):
            raise ValueError("checkpoint hash does not match contents")
        return cp


def checkpoint_hash(checkpoint: Checkpoint) -> str:
    return hashlib.sha256(
        CHECKPOINT_DOMAIN + canonical_json(checkpoint.unsigned_dict())).hexdigest()


def checkpoint_structure_errors(cp) -> list[str]:
    errors: list[str] = []
    if not isinstance(cp, Checkpoint):
        return ["not a Checkpoint"]
    if not _is_safe_id(cp.robot_id):
        errors.append("robot_id must be a safe id <=128 chars")
    if not _is_int(cp.upto_seq) or not (1 <= cp.upto_seq <= 10_000_000):
        errors.append("upto_seq must be an int >= 1")
    for name in ("head_hash", "prev_checkpoint_hash", "signature"):
        value = getattr(cp, name)
        if not isinstance(value, str) or not _HEX64.match(value):
            errors.append(f"{name} must be 64 lowercase hex chars")
    if not _is_int(cp.day) or not (0 <= cp.day <= 1_000_000):
        errors.append("day must be a non-negative int")
    if not _is_int(cp.spent_today) or not (0 <= cp.spent_today <= 10**12):
        errors.append("spent_today must be a non-negative int")
    if not _is_int(cp.key_version) or not (1 <= cp.key_version <= 10_000):
        errors.append("key_version must be an int >= 1")
    if not isinstance(cp.spent_by_category, dict) or not _json_safe(cp.spent_by_category):
        errors.append("spent_by_category must be a bounded JSON object")
    elif sum(v for v in cp.spent_by_category.values() if _is_int(v)) != cp.spent_today \
            or any(not _is_int(v) or v < 0 or k not in KNOWN_CATEGORIES
                   for k, v in cp.spent_by_category.items()):
        errors.append("spent_by_category must sum to spent_today")
    return errors


class MemoryChain:
    """Append-only local chain a robot (miner) maintains for itself."""

    def __init__(self, robot_id: str, registry=None, checkpoint_every: int | None = None) -> None:
        if checkpoint_every is not None:
            if not _is_int(checkpoint_every) or checkpoint_every < 1:
                raise ValueError("checkpoint_every must be a positive int")
            if registry is None:
                raise ValueError("checkpoints are signed; a registry is required")
        if not _is_safe_id(robot_id):
            raise ValueError("robot_id must be a safe id <=128 chars")
        self.robot_id = robot_id
        self.registry = registry
        self.checkpoint_every = checkpoint_every
        self._episodes: list[Episode] = []
        self._checkpoints: list[Checkpoint] = []
        # O(1) duplicate checks; scanning the whole chain per append
        # made building a long chain quadratic.
        self._seen_ids: set[str] = set()
        self._seen_nonces: set[str] = set()
        self._seen_tasks: set[str] = set()

    @property
    def episodes(self) -> list[Episode]:
        """Deep copies: mutating a returned episode/list must not
        rewrite stored chain state (append() is the only way in)."""
        return copy.deepcopy(self._episodes)

    @property
    def checkpoints(self) -> list[Checkpoint]:
        return copy.deepcopy(self._checkpoints)

    @property
    def last_day(self) -> int | None:
        return self._episodes[-1].day if self._episodes else None

    def has_episode_id(self, episode_id: str) -> bool:
        return episode_id in self._seen_ids

    def has_nonce(self, nonce: str) -> bool:
        return nonce in self._seen_nonces

    def has_task(self, task_id: str) -> bool:
        return task_id in self._seen_tasks

    @property
    def head_hash(self) -> str:
        if not self._episodes:
            return GENESIS_HASH
        return episode_hash(self._episodes[-1])

    @property
    def head_seq(self) -> int:
        return self._episodes[-1].seq if self._episodes else 0

    def append(self, episode: Episode) -> Episode:
        errors = episode_structure_errors(episode)
        if errors:
            raise ValueError("; ".join(errors))
        if episode.robot_id != self.robot_id:
            raise ValueError("episode belongs to a different robot")
        if episode.prev_hash != self.head_hash:
            raise ValueError("prev_hash does not match current chain head")
        if episode.seq != self.head_seq + 1:
            raise ValueError(f"seq gap/fork: expected {self.head_seq + 1}, got {episode.seq}")
        if self._episodes and episode.day < self._episodes[-1].day:
            raise ValueError("episode day goes backwards")
        if episode.episode_id in self._seen_ids:
            raise ValueError("duplicate episode_id")
        if episode.nonce in self._seen_nonces:
            raise ValueError("duplicate nonce")
        if episode.task_id in self._seen_tasks:
            raise ValueError("duplicate task_id (task already in memory)")
        if self.registry is not None and not self.registry.verify_historical(
                episode.robot_id, episode.signing_payload(),
                episode.signature, episode.key_version):
            raise ValueError("episode signature does not verify")
        stored = copy.deepcopy(episode)
        self._episodes.append(stored)
        self._seen_ids.add(stored.episode_id)
        self._seen_nonces.add(stored.nonce)
        self._seen_tasks.add(stored.task_id)
        if self.checkpoint_every and stored.seq % self.checkpoint_every == 0:
            self.make_checkpoint()
        return copy.deepcopy(stored)

    def make_checkpoint(self) -> Checkpoint:
        if self.registry is None:
            raise ValueError("checkpoints are signed; a registry is required")
        if not self._episodes:
            raise ValueError("cannot checkpoint an empty chain")
        last = self._episodes[-1]
        by_category: dict[str, int] = {}
        # Days are monotonic in the chain, so only the same-day tail
        # contributes; scanning all history per checkpoint was quadratic
        # with checkpoint_every=1.
        for ep in reversed(self._episodes):
            if ep.day != last.day:
                break
            by_category[ep.category] = by_category.get(ep.category, 0) + ep.spend_units
        identity = self.registry.get(self.robot_id)
        if identity is None:
            raise KeyError(f"unknown robot: {self.robot_id}")
        cp = Checkpoint(
            robot_id=self.robot_id,
            upto_seq=last.seq,
            head_hash=self.head_hash,
            prev_checkpoint_hash=(checkpoint_hash(self._checkpoints[-1])
                                  if self._checkpoints else GENESIS_HASH),
            day=last.day,
            spent_today=sum(by_category.values()),
            spent_by_category=dict(sorted(by_category.items())),
            key_version=identity.key_version,
        )
        cp.signature = self.registry.sign_payload(self.robot_id, cp.signing_payload())
        self._checkpoints.append(cp)
        return copy.deepcopy(cp)

    def verify_local(self, registry=None) -> bool:
        """Full local integrity: structure, contiguous seq, linkage,
        uniqueness, monotonic day, checkpoint linkage — and, when a
        registry is supplied, every episode/checkpoint signature against
        its recorded key version (this is what catches editing the last
        episode, which the hash chain alone cannot)."""
        registry = registry if registry is not None else self.registry
        prev = GENESIS_HASH
        seen_ids: set[str] = set()
        seen_nonces: set[str] = set()
        seen_tasks: set[str] = set()
        last_day = None
        for index, ep in enumerate(self._episodes, start=1):
            if episode_structure_errors(ep):
                return False
            if ep.robot_id != self.robot_id or ep.seq != index or ep.prev_hash != prev:
                return False
            if last_day is not None and ep.day < last_day:
                return False
            last_day = ep.day
            if ep.episode_id in seen_ids or ep.nonce in seen_nonces or ep.task_id in seen_tasks:
                return False
            seen_ids.add(ep.episode_id)
            seen_nonces.add(ep.nonce)
            seen_tasks.add(ep.task_id)
            if registry is not None and not registry.verify_historical(
                    ep.robot_id, ep.signing_payload(), ep.signature, ep.key_version):
                return False
            prev = episode_hash(ep)
        # Expected checkpoint spend via one sweep (per-checkpoint
        # rescans of history would be quadratic).
        totals_by_day: dict[int, dict[str, int]] = {}
        expected_spend: dict[int, dict[str, int]] = {}
        pointer = 0
        for cp in sorted(self._checkpoints, key=lambda c: c.upto_seq
                         if _is_int(c.upto_seq) else 0):
            while pointer < len(self._episodes) \
                    and _is_int(cp.upto_seq) \
                    and self._episodes[pointer].seq <= cp.upto_seq:
                ep = self._episodes[pointer]
                day_totals = totals_by_day.setdefault(ep.day, {})
                day_totals[ep.category] = day_totals.get(ep.category, 0) + ep.spend_units
                pointer += 1
            expected_spend[id(cp)] = (dict(totals_by_day.get(cp.day, {}))
                                      if _is_int(cp.day) else {})
        prev_cp = GENESIS_HASH
        prev_cp_seq = 0
        for cp in self._checkpoints:
            if checkpoint_structure_errors(cp):
                return False
            if cp.robot_id != self.robot_id or cp.prev_checkpoint_hash != prev_cp:
                return False
            if cp.upto_seq > len(self._episodes) or cp.upto_seq <= prev_cp_seq:
                return False
            prev_cp_seq = cp.upto_seq
            if episode_hash(self._episodes[cp.upto_seq - 1]) != cp.head_hash:
                return False
            # Spend/day claimed by the checkpoint must recompute from
            # the episodes it anchors, not merely be signed.
            if cp.day != self._episodes[cp.upto_seq - 1].day:
                return False
            by_category = expected_spend[id(cp)]
            if by_category != cp.spent_by_category \
                    or sum(by_category.values()) != cp.spent_today:
                return False
            if registry is not None and not registry.verify_historical(
                    cp.robot_id, cp.signing_payload(), cp.signature, cp.key_version):
                return False
            prev_cp = checkpoint_hash(cp)
        return True


def tampered(episode: Episode, **changes) -> Episode:
    """Helper for attack tests/demos: copy an episode with fields changed
    but the original signature kept (as an attacker without the key would).
    Deep-copied so mutating the forgery cannot mutate the original."""
    return replace(copy.deepcopy(episode), **copy.deepcopy(changes))
