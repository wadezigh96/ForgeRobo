"""Rental market: pay per execution, royalties split, reputation lives.

Every rental of a licensed skill splits the price three ways:
  creator 70% | validator 20% | subnet 10%
The price always comes from the registry — a renter cannot name its own
price, and may pin the price it saw (``expected_price_cents``) so a silent
repricing refuses the rental instead of charging more.

Reputation only moves on independent rentals: renting your own skill (or a
rental validated by its own creator) still pays royalties but cannot move
reputation, and repeated successes from the same renter count less each
time, so wash-trading reputation gets expensive fast. If reputation falls
below the floor the skill automatically loses its license.

Every rental re-verifies that the code being rented is byte-identical
(by hash) to the code that passed the exam. Swapped code suspends the
license on the spot; it must pass a fresh exam to rent again.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .environment import WORKLOADS
from .registry import policy_code_hash, validate_price_cents

REPUTATION_FLOOR = 60.0
_REPUTATION_ALPHA = 0.15
_SHARES = (70, 20, 10)  # creator, validator, subnet (percent)


def split_royalty(price_cents: int) -> tuple[int, int, int]:
    """(creator, validator, subnet) in cents; always sums to the price.

    Largest-remainder rounding: floor each share, then hand the leftover
    cents to the largest fractional parts (ties favour creator, then
    validator). No cent is created or destroyed at any price, including
    1-cent executions, and no share is off by a full cent from its exact
    percentage.
    """
    price_cents = validate_price_cents(price_cents)
    exact = [price_cents * share / 100 for share in _SHARES]
    parts = [int(value) for value in exact]
    leftover = price_cents - sum(parts)
    order = sorted(range(3), key=lambda i: (-(exact[i] - parts[i]), i))
    for i in order[:leftover]:
        parts[i] += 1
    return parts[0], parts[1], parts[2]


@dataclass
class LedgerEntry:
    skill_id: str
    renter: str
    validator: str
    price_cents: int
    creator_cents: int
    validator_cents: int
    subnet_cents: int
    success: bool
    reputation_after: float
    workload: str = "delivery"
    self_rental: bool = False
    reputation_counted: bool = True


@dataclass
class RentalMarket:
    registry: object
    ledger: list = field(default_factory=list)
    balances: dict = field(default_factory=dict)

    def _credit(self, account: str, cents: int) -> None:
        self.balances[account] = self.balances.get(account, 0) + cents

    def rent_and_execute(
        self,
        skill_id: str,
        renter: str,
        validator: str,
        success: bool,
        workload: str = "delivery",
        expected_price_cents: int | None = None,
    ):
        if not isinstance(renter, str) or not renter.strip():
            raise ValueError("renter must be a non-empty identity")
        if not isinstance(validator, str) or not validator.strip():
            raise ValueError("validator must be a non-empty identity")
        if type(success) is not bool:
            raise ValueError("success must be a boolean execution outcome")
        if workload not in WORKLOADS:
            raise ValueError(f"unknown workload {workload!r}; expected one of {WORKLOADS}")
        renter, validator = renter.strip(), validator.strip()

        skill = self.registry.get(skill_id)
        if skill.revoked:
            raise ValueError(f"skill {skill.name!r} is revoked and cannot be rented")
        if not skill.licensed or workload not in skill.licensed_workloads:
            raise ValueError(
                f"skill {skill.name!r} is not licensed for {workload} and cannot be rented"
            )
        # The rented code must be the examined code.
        actual_hash = policy_code_hash(skill.factory)
        if (
            skill.licensed_code_hash is None
            or actual_hash != skill.licensed_code_hash
            or actual_hash != skill.code_hash
        ):
            skill.suspend_license()
            raise ValueError(
                f"skill {skill.name!r} code changed since its exam; "
                "license suspended until it passes a fresh exam"
            )
        price = validate_price_cents(skill.price_cents)
        if expected_price_cents is not None and expected_price_cents != price:
            raise ValueError(
                f"price changed: renter expected {expected_price_cents} cents, "
                f"registry price is {price} cents"
            )

        creator_c, validator_c, subnet_c = split_royalty(price)
        self._credit(f"creator:{skill.creator}", creator_c)
        self._credit(f"validator:{validator}", validator_c)
        self._credit("subnet:skillforge", subnet_c)

        self_rental = renter == skill.creator
        reputation_counted = not self_rental and validator != skill.creator
        skill.rentals += 1
        if success and reputation_counted:
            skill.successes += 1

        current = skill.reputation if skill.reputation is not None else 0.0
        if reputation_counted:
            if success:
                prior = sum(
                    1
                    for e in self.ledger
                    if e.skill_id == skill_id
                    and e.renter == renter
                    and e.success
                    and e.reputation_counted
                )
                weight = _REPUTATION_ALPHA / (1 + prior)
                target = 100.0
            else:
                # Failures always count at full weight: safety signal.
                weight = _REPUTATION_ALPHA
                target = 0.0
            skill.reputation = round(current + weight * (target - current), 1)
            if skill.reputation < REPUTATION_FLOOR:
                skill.suspend_license()  # reputation collapse: license revoked

        entry = LedgerEntry(
            skill_id=skill_id,
            renter=renter,
            validator=validator,
            price_cents=price,
            creator_cents=creator_c,
            validator_cents=validator_c,
            subnet_cents=subnet_c,
            success=success,
            reputation_after=skill.reputation,
            workload=workload,
            self_rental=self_rental,
            reputation_counted=reputation_counted,
        )
        self.ledger.append(entry)
        return entry

    def total_paid_cents(self) -> int:
        return sum(e.price_cents for e in self.ledger)
