"""Owner policy: per-task limit, daily limit, per-category daily limits,
kill switch.

Spend is denominated in abstract units (energy, API credits, stablecoin
cents — the subnet defines the unit). The same guard pattern as a spending
wallet, applied to robot actions.

Fail-closed rules learned from attack testing:

* Spend must be a positive ``int``. Zero-spend "work", negative spend,
  floats (including NaN, whose comparisons are all False and which used to
  sail through every ``>`` check), bools and strings are all rejected.
* ``day`` must be a non-negative ``int``; negative or fractional days used
  to open fresh daily buckets and reset the daily limit at will.
* If ``category_daily_limits`` is configured, a category missing from it
  is denied (limit 0), not unlimited. Categories are a closed set, so a
  miner cannot invent a fresh category to escape its cap.
* The kill switch is checked on every ``check``/``charge``. Note the
  deployment caveat in the README: miner-side and validator-side policy
  objects must reflect the same owner state (on a real subnet the policy
  lives on-chain); flipping only the robot's local copy does not stop a
  cheating miner, which is why the validator keeps its own mirror.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

KNOWN_CATEGORIES = frozenset({"delivery", "inspection"})
MAX_LIMIT = 10**12
MAX_DAY = 1_000_000
_SAFE_OWNER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass
class SpendingPolicy:
    owner_id: str
    per_task_limit: int
    daily_limit: int
    kill_switch: bool = False
    category_daily_limits: dict[str, int] | None = None
    _spent_by_day: dict[int, int] = field(default_factory=dict)
    _spent_by_day_category: dict[tuple[int, str], int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.owner_id, str) or not _SAFE_OWNER.match(self.owner_id):
            raise ValueError("owner_id must be a safe id (1..128 chars, [A-Za-z0-9._:-])")
        if not isinstance(self.kill_switch, bool):
            raise ValueError("kill_switch must be a bool")
        for name, limit in (("per_task_limit", self.per_task_limit),
                            ("daily_limit", self.daily_limit)):
            if not _is_int(limit) or not (0 < limit <= MAX_LIMIT):
                raise ValueError(f"{name} must be a positive int <= {MAX_LIMIT}")
        if self.per_task_limit > self.daily_limit:
            raise ValueError("per-task limit cannot exceed daily limit")
        if self.category_daily_limits is not None:
            if not isinstance(self.category_daily_limits, dict):
                raise ValueError("category_daily_limits must be a dict")
            for category, limit in self.category_daily_limits.items():
                if category not in KNOWN_CATEGORIES:
                    raise ValueError(f"unknown category in limits: {category!r}")
                if not _is_int(limit) or not (0 < limit <= self.daily_limit):
                    raise ValueError(
                        f"category limit for {category} must be a positive int "
                        "no larger than the daily limit")
            # Copy so later mutation of the caller's dict cannot widen policy.
            self.category_daily_limits = dict(self.category_daily_limits)

    def spent_on(self, day: int) -> int:
        return self._spent_by_day.get(day, 0) if _is_int(day) else 0

    def spent_on_category(self, day: int, category: str) -> int:
        if not _is_int(day) or not isinstance(category, str):
            return 0
        return self._spent_by_day_category.get((day, category), 0)

    def copy(self) -> "SpendingPolicy":
        """Independent copy (limits, kill switch, and spend state).

        A validator copies each policy at construction so later mutation
        of the caller's object cannot widen validator limits, and so one
        policy object shared between robot and validator (or two robots)
        cannot be double-charged or share a daily bucket by aliasing.
        """
        clone = SpendingPolicy(
            self.owner_id, self.per_task_limit, self.daily_limit,
            kill_switch=self.kill_switch,
            category_daily_limits=(dict(self.category_daily_limits)
                                   if self.category_daily_limits is not None else None))
        clone._spent_by_day = dict(self._spent_by_day)
        clone._spent_by_day_category = dict(self._spent_by_day_category)
        return clone

    def check(self, spend_units, day, category: str = "delivery") -> tuple[bool, str]:
        if self.kill_switch:
            return False, "kill switch is on"
        if not _is_int(spend_units):
            return False, "spend must be an integer number of units"
        if spend_units <= 0:
            return False, "spend must be positive (zero/negative spend is not work)"
        if spend_units > MAX_LIMIT:
            return False, "spend exceeds maximum representable units"
        if not _is_int(day) or not (0 <= day <= MAX_DAY):
            return False, "day must be a non-negative integer"
        if not isinstance(category, str) or category not in KNOWN_CATEGORIES:
            return False, f"unknown task category: {category!r}"
        if spend_units > self.per_task_limit:
            return False, f"spend {spend_units} exceeds per-task limit {self.per_task_limit}"
        if self.category_daily_limits is not None:
            cap = self.category_daily_limits.get(category)
            if cap is None:
                return False, f"category {category} has no allowance in policy"
            if self.spent_on_category(day, category) + spend_units > cap:
                return False, (f"spend would exceed {category} daily limit {cap} "
                               f"(already spent {self.spent_on_category(day, category)})")
        if self.spent_on(day) + spend_units > self.daily_limit:
            return False, f"spend would exceed daily limit {self.daily_limit}"
        return True, "within policy"

    def charge(self, spend_units, day, category: str = "delivery") -> tuple[bool, str]:
        ok, reason = self.check(spend_units, day, category)
        if ok:
            self._spent_by_day[day] = self.spent_on(day) + spend_units
            key = (day, category)
            self._spent_by_day_category[key] = self.spent_on_category(day, category) + spend_units
        return ok, reason

    def restore_day_spent(self, day: int, total: int,
                          by_category: dict[str, int]) -> None:
        """Seed cumulative spend from a verified checkpoint.

        Only for validator restart/checkpoint seeding; values must be
        internally consistent so a forged checkpoint cannot *lower* the
        recorded spend below the sum of its category parts.
        """
        if not _is_int(day) or not (0 <= day <= MAX_DAY) \
                or not _is_int(total) or not (0 <= total <= MAX_LIMIT):
            raise ValueError("invalid checkpoint spend")
        if not isinstance(by_category, dict):
            raise ValueError("invalid checkpoint category spend")
        for category, amount in by_category.items():
            if category not in KNOWN_CATEGORIES or not _is_int(amount) or amount < 0:
                raise ValueError("invalid checkpoint category spend")
        if sum(by_category.values()) != total:
            raise ValueError("checkpoint category spend does not sum to total")
        if total > self.daily_limit:
            raise ValueError("checkpoint spend exceeds daily limit")
        if self.category_daily_limits is not None:
            for category, amount in by_category.items():
                cap = self.category_daily_limits.get(category)
                if amount > 0 and (cap is None or amount > cap):
                    raise ValueError(
                        "checkpoint category spend exceeds category daily limit")
        # Restoring must never *lower* already-recorded spend: a forked
        # or stale checkpoint seeded into a validator that already
        # charged work that day would otherwise reset the daily budget.
        if total < self.spent_on(day):
            raise ValueError("checkpoint spend would lower recorded daily spend")
        for category in KNOWN_CATEGORIES:
            if by_category.get(category, 0) < self.spent_on_category(day, category):
                raise ValueError(
                    "checkpoint spend would lower recorded category spend")
        self._spent_by_day[day] = total
        for category, amount in by_category.items():
            self._spent_by_day_category[(day, category)] = amount

    def snapshot_limits(self) -> dict:
        return {
            "owner_id": self.owner_id,
            "per_task_limit": self.per_task_limit,
            "daily_limit": self.daily_limit,
            "category_daily_limits": (dict(self.category_daily_limits)
                                      if self.category_daily_limits is not None else None),
        }

    def set_kill_switch(self, owner_id: str, on: bool) -> None:
        if owner_id != self.owner_id:
            raise PermissionError("only the owner can flip the kill switch")
        if not isinstance(on, bool):
            raise ValueError("kill switch value must be a bool")
        self.kill_switch = on
