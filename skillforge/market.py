"""Rental market: pay per execution, royalties split, reputation lives.

Every rental of a licensed skill splits the price three ways:
  creator 70% | validator 20% | subnet 10%
The price always comes from the registry — a renter cannot name its own
price. Reputation moves with real execution outcomes; if it falls below
the floor the skill automatically loses its license.
"""
from __future__ import annotations

from dataclasses import dataclass, field

REPUTATION_FLOOR = 60.0
_REPUTATION_ALPHA = 0.15


def split_royalty(price_cents: int) -> tuple[int, int, int]:
    """(creator, validator, subnet) in cents; always sums to the price."""
    if price_cents <= 0:
        raise ValueError("price must be positive")
    validator_share = price_cents * 20 // 100
    subnet_share = price_cents * 10 // 100
    creator_share = price_cents - validator_share - subnet_share
    return creator_share, validator_share, subnet_share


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


@dataclass
class RentalMarket:
    registry: object
    ledger: list = field(default_factory=list)
    balances: dict = field(default_factory=dict)

    def _credit(self, account: str, cents: int) -> None:
        self.balances[account] = self.balances.get(account, 0) + cents

    def rent_and_execute(self, skill_id: str, renter: str, validator: str, success: bool):
        skill = self.registry.get(skill_id)
        if skill.revoked:
            raise ValueError(f"skill {skill.name!r} is revoked and cannot be rented")
        if not skill.licensed:
            raise ValueError(f"skill {skill.name!r} is not licensed and cannot be rented")

        creator_c, validator_c, subnet_c = split_royalty(skill.price_cents)
        self._credit(f"creator:{skill.creator}", creator_c)
        self._credit(f"validator:{validator}", validator_c)
        self._credit("subnet:skillforge", subnet_c)

        skill.rentals += 1
        if success:
            skill.successes += 1
        target = 100.0 if success else 0.0
        current = skill.reputation if skill.reputation is not None else 0.0
        skill.reputation = round(current + _REPUTATION_ALPHA * (target - current), 1)
        if skill.reputation < REPUTATION_FLOOR:
            skill.licensed = False  # reputation collapse: license auto-revoked

        entry = LedgerEntry(
            skill_id=skill_id,
            renter=renter,
            validator=validator,
            price_cents=skill.price_cents,
            creator_cents=creator_c,
            validator_cents=validator_c,
            subnet_cents=subnet_c,
            success=success,
            reputation_after=skill.reputation,
        )
        self.ledger.append(entry)
        return entry

    def total_paid_cents(self) -> int:
        return sum(e.price_cents for e in self.ledger)
