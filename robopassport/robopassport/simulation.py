"""Warehouse robot simulator (the miner side).

Deterministic grid world: the robot drives from its position to a shelf,
picks an item, drives to a drop zone (delivery), or drives to a zone and
inspects it (inspection). No randomness — same instruction always yields
the same episode, which is what makes validator scoring reproducible.
"""

from __future__ import annotations

from .identity import IdentityRegistry, is_safe_id
from .memory import Episode, MemoryChain
from .policy import MAX_LIMIT, SpendingPolicy

MAX_COORD = 1_000_000


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_point(name: str, point) -> tuple[int, int]:
    if (not isinstance(point, (tuple, list)) or len(point) != 2
            or not all(_is_int(v) and abs(v) <= MAX_COORD for v in point)):
        raise ValueError(f"{name} must be a pair of ints within +/-{MAX_COORD}")
    return int(point[0]), int(point[1])


def _check_text(name: str, value, max_chars: int = 128) -> None:
    if (not isinstance(value, str) or not value or len(value) > max_chars
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
        raise ValueError(f"{name} must be 1..{max_chars} printable chars")


class WarehouseRobot:
    def __init__(
        self,
        robot_id: str,
        registry: IdentityRegistry,
        policy: SpendingPolicy,
        start: tuple[int, int] = (0, 0),
        battery: int = 100,
        checkpoint_every: int | None = None,
    ) -> None:
        if not _is_int(battery) or not (0 <= battery <= 100):
            raise ValueError("battery must be an int in 0..100")
        self.robot_id = robot_id
        self.registry = registry
        self.policy = policy
        self.position = _check_point("start", start)
        self.battery = battery
        self.chain = MemoryChain(robot_id, registry=registry,
                                 checkpoint_every=checkpoint_every)
        self._counter = 0

    @staticmethod
    def _distance(a: tuple[int, int], b: tuple[int, int]) -> int:
        return abs(a[0] - b[0]) + abs(a[1] - b[1])

    def run_task(self, task_id: str, item: str, shelf: tuple[int, int],
                 drop: tuple[int, int], day: int = 1,
                 spend_units: int | None = None) -> Episode:
        """Execute one pick-and-deliver (category ``delivery``) task.

        The episode is appended to the robot's own chain only if policy
        accepts the spend and the battery covers the trip; a denied task
        still returns a signed episode (outcome=denied) so validators can
        see the attempt, but it is not charged and does not consume a
        sequence number in the chain.
        """
        shelf = _check_point("shelf", shelf)
        drop = _check_point("drop", drop)
        _check_text("item", item)
        distance = self._distance(self.position, shelf) + self._distance(shelf, drop)
        return self._emit(
            task_id=task_id, category="delivery", day=day, distance=distance,
            spend_units=spend_units, end_position=drop,
            instruction={"type": "pick_and_deliver", "item": item,
                         "shelf": list(shelf), "drop": list(drop)},
            delivered_outcome={"status": "delivered", "item": item, "drop": list(drop)},
            denied_outcome={"status": "denied", "item": item, "drop": list(drop)},
            gripper="closed")

    def run_inspection(self, task_id: str, zone: tuple[int, int], day: int = 1,
                       spend_units: int | None = None) -> Episode:
        """Execute one inspection round (category ``inspection``)."""
        zone = _check_point("zone", zone)
        distance = self._distance(self.position, zone)
        return self._emit(
            task_id=task_id, category="inspection", day=day, distance=distance,
            spend_units=spend_units, end_position=zone,
            instruction={"type": "inspection_round", "zone": list(zone)},
            delivered_outcome={"status": "inspected", "zone": list(zone)},
            denied_outcome={"status": "denied", "zone": list(zone)},
            gripper="open")

    def _emit(self, *, task_id, category, day, distance, spend_units,
              end_position, instruction, delivered_outcome, denied_outcome,
              gripper) -> Episode:
        if not is_safe_id(task_id):
            raise ValueError("task_id must be a safe id <=128 chars")
        if not _is_int(day) or not (0 <= day <= 1_000_000):
            raise ValueError("day must be a non-negative int")
        if spend_units is not None and (not _is_int(spend_units)
                                        or not (1 <= spend_units <= MAX_LIMIT)):
            raise ValueError("spend_units must be a positive int")
        identity = self.registry.get(self.robot_id)
        if identity is None:
            raise KeyError(f"unknown robot: {self.robot_id}")
        # All failure modes that used to fire *after* policy charge /
        # battery drain / position move (revoked identity at signing,
        # duplicate task/id/nonce or backwards day at chain append) are
        # checked up front, so a rejected task mutates no state.
        if identity.revoked:
            raise ValueError("revoked identity cannot sign")
        if self.policy.owner_id != identity.owner_id:
            raise ValueError("policy owner does not match identity owner")
        if self.chain.has_task(task_id):
            raise ValueError("duplicate task_id (task already in memory)")
        if self.chain.last_day is not None and day < self.chain.last_day:
            raise ValueError("episode day goes backwards")
        next_counter = self._counter + 1
        if (self.chain.has_episode_id(f"{self.robot_id}-ep{next_counter:03d}")
                or self.chain.has_nonce(f"nonce-{self.robot_id}-{next_counter:03d}")):
            raise ValueError("episode id/nonce collision with existing chain")
        self._counter = next_counter
        spend = distance if spend_units is None else spend_units

        if distance > self.battery:
            ok, reason = False, "insufficient battery for trip"
        else:
            ok, reason = self.policy.charge(spend, day, category)
        if ok:
            self.position = end_position
            self.battery -= distance
            outcome = dict(delivered_outcome)
        else:
            outcome = dict(denied_outcome, reason=reason)

        episode = Episode(
            episode_id=f"{self.robot_id}-ep{self._counter:03d}",
            robot_id=self.robot_id,
            task_id=task_id,
            instruction=instruction,
            sensor_summary={
                "distance_cells": distance,
                "battery_after": self.battery,
                "collisions": 0,
                "gripper": gripper if ok else "open",
                "lidar_min_m": 1.2,
            },
            outcome=outcome,
            spend_units=spend,
            day=day,
            nonce=f"nonce-{self.robot_id}-{self._counter:03d}",
            prev_hash=self.chain.head_hash,
            seq=self.chain.head_seq + 1,
            category=category,
            key_version=identity.key_version,
        )
        episode.signature = self.registry.sign_payload(
            self.robot_id, episode.signing_payload())
        if ok:
            self.chain.append(episode)
        return episode
