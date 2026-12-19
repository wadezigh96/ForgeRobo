"""Independent validator: PoPW-style scoring of robot memory episodes.

Score 0-100 from five checks. Any critical failure (malformed episode,
bad/stale signature, revoked identity, broken chain or sequence gap,
replay, over-limit spend, outcome mismatch) rejects the episode and caps
the score below the acceptance threshold, mirroring how a subnet
validator would refuse to reward unverifiable work.

State is per robot: chain head, last sequence, last day, and seen
episode ids / nonces scoped to that robot (one robot's nonce must not
block another robot's honest work). Task ids are *subnet-global*: a task
already rewarded to any robot cannot be claimed again by a second
(sybil) identity under a fresh episode id. If a deployment reuses task
ids per robot, it must namespace them before submission.

Day handling: episode ``day`` is miner-claimed, so the validator at
minimum requires it to be monotonic per robot (no going back to an old
daily bucket). Pin ``current_day`` (and ``advance_day``) to model the
validator's own clock; then episodes for any other day are rejected, so
incrementing the claimed day cannot reset the daily/category budgets.
On a real subnet the day comes from chain time, not the miner.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .identity import IdentityRegistry
from .memory import (GENESIS_HASH, Checkpoint, Episode, checkpoint_hash,
                     checkpoint_structure_errors, episode_hash,
                     episode_structure_errors)
from .policy import SpendingPolicy

ACCEPT_THRESHOLD = 70
_WEIGHTS = {"identity_signature": 25, "chain_continuity": 25,
            "anti_replay": 20, "outcome_consistency": 20,
            "policy_compliance": 10}


@dataclass
class ValidationResult:
    episode_id: str
    score: int
    accepted: bool
    checks: dict[str, bool] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_point(value) -> bool:
    return (isinstance(value, list) and len(value) == 2
            and all(_is_int(v) and abs(v) <= 10**6 for v in value))


class Validator:
    def __init__(self, registry: IdentityRegistry,
                 policies: dict[str, SpendingPolicy],
                 current_day: int | None = None) -> None:
        if current_day is not None and (not _is_int(current_day)
                                        or not (0 <= current_day <= 1_000_000)):
            raise ValueError("current_day must be a non-negative int or None")
        if not isinstance(policies, dict) or not all(
                isinstance(k, str) and isinstance(v, SpendingPolicy)
                for k, v in policies.items()):
            raise ValueError("policies must map robot_id -> SpendingPolicy")
        self.registry = registry
        # Copy dict and each policy: mutating the caller's dict/object
        # afterwards must not widen validator limits, and a policy object
        # shared with the robot must not be double-charged by aliasing.
        # Flip the kill switch via validator.policies[robot_id].
        self.policies = {robot_id: policy.copy()
                         for robot_id, policy in policies.items()}
        self.current_day = current_day
        self._head: dict[str, str] = {}
        self._last_seq: dict[str, int] = {}
        self._last_day: dict[str, int] = {}
        self._last_checkpoint_hash: dict[str, str] = {}
        self._seen_ids: dict[str, set[str]] = {}
        self._seen_nonces: dict[str, set[str]] = {}
        self._seen_tasks: dict[str, set[str]] = {}
        self._seen_tasks_global: set[str] = set()

    def head_for(self, robot_id: str) -> str:
        return self._head.get(robot_id, GENESIS_HASH)

    def seq_for(self, robot_id: str) -> int:
        return self._last_seq.get(robot_id, 0)

    def advance_day(self, day: int) -> None:
        if not _is_int(day) or not (0 <= day <= 1_000_000):
            raise ValueError("day must be a non-negative int")
        if self.current_day is not None and day < self.current_day:
            raise ValueError("validator day cannot go backwards")
        self.current_day = day

    def seed_from_checkpoint(self, checkpoint: Checkpoint,
                             allow_historical: bool = False) -> None:
        """Resume validation from a signed checkpoint (validator restart
        or late join) instead of replaying from genesis.

        Fail-closed: the checkpoint must be structurally sound, signed by
        the robot's current key (a pre-rotation checkpoint needs the
        explicit ``allow_historical=True`` trust decision), strictly
        ahead of current state (no rollback to an older head), and its
        cumulative spend must restore cleanly into policy — so seeding
        cannot reset daily/category budgets.

        Known limit: seen episode/task ids before the checkpoint are not
        recoverable from the checkpoint alone; sequence/head continuity
        still prevents replaying old *episodes*, but re-claiming an old
        *task id* in a new episode after seeding is only detectable with
        full history (or a future task-set commitment in checkpoints).
        """
        if not isinstance(allow_historical, bool):
            raise ValueError("allow_historical must be a bool")
        errors = checkpoint_structure_errors(checkpoint)
        if errors:
            raise ValueError("; ".join(errors))
        if self.current_day is not None and checkpoint.day > self.current_day:
            raise ValueError("checkpoint day is ahead of the validator clock")
        robot_id = checkpoint.robot_id
        identity = self.registry.get(robot_id)
        if identity is None or identity.revoked:
            raise ValueError("checkpoint identity unknown or revoked")
        policy = self.policies.get(robot_id)
        if policy is None:
            raise ValueError("no policy registered for robot")
        if policy.owner_id != identity.owner_id:
            raise ValueError("policy owner does not match identity owner")
        if checkpoint.upto_seq <= self.seq_for(robot_id):
            raise ValueError("checkpoint does not advance current state (rollback)")
        if checkpoint.day < self._last_day.get(robot_id, 0):
            raise ValueError("checkpoint day goes backwards")
        known_cp = self._last_checkpoint_hash.get(robot_id)
        if known_cp is not None and checkpoint.prev_checkpoint_hash != known_cp:
            raise ValueError("checkpoint does not extend known checkpoint chain")
        if known_cp is None and self.seq_for(robot_id) > 0:
            # Already advanced by validating episodes: reseeding from a
            # checkpoint would let a forked signed checkpoint replace
            # the known head/history. Seeding is for fresh validators
            # (or extending a known checkpoint chain).
            raise ValueError(
                "validator already has episode state for this robot; "
                "refusing to reseed from a checkpoint")
        if checkpoint.key_version != identity.key_version and not allow_historical:
            raise ValueError(
                f"checkpoint signed with stale key version {checkpoint.key_version} "
                f"(current {identity.key_version}); pass allow_historical=True "
                "only if that anchor is independently trusted")
        if allow_historical:
            sig_ok = self.registry.verify_historical(
                robot_id, checkpoint.signing_payload(),
                checkpoint.signature, checkpoint.key_version)
        else:
            sig_ok = self.registry.verify(
                robot_id, checkpoint.signing_payload(),
                checkpoint.signature, key_version=checkpoint.key_version)
        if not sig_ok:
            raise ValueError("checkpoint signature does not verify")
        # Restore spend before mutating head state; raises on inconsistency.
        policy.restore_day_spent(checkpoint.day, checkpoint.spent_today,
                                 dict(checkpoint.spent_by_category))
        self._head[robot_id] = checkpoint.head_hash
        self._last_seq[robot_id] = checkpoint.upto_seq
        self._last_day[robot_id] = checkpoint.day
        self._last_checkpoint_hash[robot_id] = checkpoint_hash(checkpoint)

    def validate(self, episode: Episode) -> ValidationResult:
        episode_id = episode.episode_id if isinstance(
            getattr(episode, "episode_id", None), str) else "<malformed>"
        errors = episode_structure_errors(episode)
        if errors:
            checks = {name: False for name in _WEIGHTS}
            checks["structure"] = False
            return ValidationResult(episode_id, 0, False, checks,
                                    [f"malformed episode: {e}" for e in errors])

        checks: dict[str, bool] = {"structure": True}
        reasons: list[str] = []
        robot_id = episode.robot_id
        identity = self.registry.get(robot_id)

        # 1. Identity active + current-key signature valid (25)
        active = identity is not None and not identity.revoked
        if not active:
            sig_ok = False
            reasons.append("identity unknown or revoked")
        elif episode.key_version != identity.key_version:
            sig_ok = False
            reasons.append(
                f"stale key version {episode.key_version} "
                f"(current {identity.key_version}); rotation cut off old keys for new work")
        else:
            sig_ok = self.registry.verify(
                robot_id, episode.signing_payload(), episode.signature,
                key_version=episode.key_version)
            if not sig_ok:
                reasons.append("signature does not match episode contents")
        checks["identity_signature"] = sig_ok

        # 2. Chain continuity + contiguous sequence (25)
        expected_seq = self.seq_for(robot_id) + 1
        chain_ok = (episode.prev_hash == self.head_for(robot_id)
                    and episode.seq == expected_seq)
        checks["chain_continuity"] = chain_ok
        if not chain_ok:
            if episode.seq == 1 and expected_seq > 1:
                reasons.append("fake genesis: chain already advanced past seq 1")
            elif episode.seq != expected_seq:
                reasons.append(
                    f"sequence gap/fork: expected seq {expected_seq}, got {episode.seq}")
            else:
                reasons.append("prev_hash does not extend the known chain head")

        # 3. Anti-replay: id/nonce per robot, task id subnet-global (20)
        replay_ok = (
            episode.episode_id not in self._seen_ids.get(robot_id, set())
            and episode.nonce not in self._seen_nonces.get(robot_id, set())
            and episode.task_id not in self._seen_tasks_global)
        checks["anti_replay"] = replay_ok
        if not replay_ok:
            reasons.append("episode id, nonce or task id already seen (replay)")

        # 4. Instruction/outcome consistency (20)
        outcome_ok = self.outcome_consistent(episode)
        checks["outcome_consistency"] = outcome_ok
        if not outcome_ok:
            reasons.append("outcome does not match instruction/sensors")

        # 5. Policy compliance: per-task + daily + category + kill switch (10)
        policy = self.policies.get(robot_id)
        if policy is None:
            policy_ok = False
            reasons.append("no policy registered for robot")
        elif identity is not None and policy.owner_id != identity.owner_id:
            policy_ok = False
            reasons.append("policy owner does not match identity owner")
        elif episode.day < self._last_day.get(robot_id, 0):
            policy_ok = False
            reasons.append("episode day goes backwards (daily-bucket replay)")
        elif self.current_day is not None and episode.day != self.current_day:
            policy_ok = False
            reasons.append(
                f"episode day {episode.day} != validator day {self.current_day}")
        else:
            policy_ok, why = policy.check(episode.spend_units, episode.day,
                                          episode.category)
            if not policy_ok:
                reasons.append(f"policy: {why}")
        checks["policy_compliance"] = policy_ok

        score = sum(w for name, w in _WEIGHTS.items() if checks[name])
        critical = not all(checks[name] for name in _WEIGHTS)
        if critical:
            score = min(score, ACCEPT_THRESHOLD - 1)
        accepted = not critical and score >= ACCEPT_THRESHOLD

        if accepted:
            # Charge first: only accepted-and-charged work advances state.
            charged, why = policy.charge(episode.spend_units, episode.day,
                                         episode.category)
            if not charged:  # defensive; check() above already passed
                checks["policy_compliance"] = False
                reasons.append(f"policy: {why}")
                return ValidationResult(episode_id, min(score, ACCEPT_THRESHOLD - 1),
                                        False, checks, reasons)
            self._head[robot_id] = episode_hash(episode)
            self._last_seq[robot_id] = episode.seq
            self._last_day[robot_id] = episode.day
            self._seen_ids.setdefault(robot_id, set()).add(episode.episode_id)
            self._seen_nonces.setdefault(robot_id, set()).add(episode.nonce)
            self._seen_tasks.setdefault(robot_id, set()).add(episode.task_id)
            self._seen_tasks_global.add(episode.task_id)

        return ValidationResult(episode_id, score, accepted, checks, reasons)

    @staticmethod
    def outcome_consistent(episode: Episode) -> bool:
        ins, out, sensors = episode.instruction, episode.outcome, episode.sensor_summary
        distance = sensors.get("distance_cells")
        if not _is_int(distance) or distance <= 0:
            return False
        # Spend is distance-denominated in this prototype; claiming less
        # spend than travelled distance is inconsistent.
        if episode.spend_units < distance:
            return False
        collisions = sensors.get("collisions")
        if not _is_int(collisions) or collisions != 0:
            return False
        battery = sensors.get("battery_after")
        if not _is_int(battery) or not (0 <= battery <= 100):
            return False
        lidar = sensors.get("lidar_min_m")
        if lidar is not None and (isinstance(lidar, bool)
                                  or not isinstance(lidar, (int, float))
                                  or not math.isfinite(lidar)
                                  or not (0 <= lidar <= 1000)):
            return False

        if episode.category == "delivery":
            if ins.get("type") != "pick_and_deliver" or out.get("status") != "delivered":
                return False
            item = ins.get("item")
            if not isinstance(item, str) or not item or out.get("item") != item:
                return False
            if not _is_point(ins.get("shelf")) or not _is_point(ins.get("drop")):
                return False
            if out.get("drop") != ins.get("drop"):
                return False
            # The shelf->drop leg alone bounds travelled distance from
            # below; understating distance_cells to shrink spend fails.
            shelf, drop = ins["shelf"], ins["drop"]
            if distance < abs(shelf[0] - drop[0]) + abs(shelf[1] - drop[1]):
                return False
            if sensors.get("gripper") != "closed":
                return False
            return True

        if episode.category == "inspection":
            if ins.get("type") != "inspection_round" or out.get("status") != "inspected":
                return False
            if not _is_point(ins.get("zone")) or out.get("zone") != ins.get("zone"):
                return False
            return True

        return False

    # Backwards-compatible private alias.
    _outcome_consistent = outcome_consistent
