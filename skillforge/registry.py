"""Skill registry: publish, version, revoke, license.

A skill is a robot policy offered for rent. Publishing records who made it,
what one execution costs, and a hash of the policy code so the exact code
that passed the validator exam is the code robots rent. Only the creator
can publish a new version of, or revoke, their own skill.

Identity here is a plain string — the prototype has no authentication;
production binds creator/renter/validator to signed subnet identities.
"""
from __future__ import annotations

import hashlib
import inspect
from dataclasses import dataclass, field

# $10,000 per execution is already absurd; capping the price keeps every
# downstream ledger (including fixed-width on-chain amounts) overflow-free.
MAX_PRICE_CENTS = 1_000_000


def validate_price_cents(price_cents) -> int:
    """Return the price if it is a sane integer number of cents, else raise."""
    if not isinstance(price_cents, int) or isinstance(price_cents, bool):
        raise ValueError("price must be an integer number of cents")
    if price_cents <= 0:
        raise ValueError("price must be positive")
    if price_cents > MAX_PRICE_CENTS:
        raise ValueError(f"price exceeds maximum of {MAX_PRICE_CENTS} cents")
    return price_cents


def _validate_identity(value, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"skill needs a non-empty {field_name}")
    return value.strip()


def policy_code_hash(factory) -> str:
    """Hash the policy class source; falls back to its qualified name."""
    target = factory if inspect.isclass(factory) else type(factory)
    try:
        source = inspect.getsource(target)
    except (OSError, TypeError):
        source = f"{target.__module__}.{target.__qualname__}"
    return hashlib.sha256(source.encode()).hexdigest()


@dataclass
class Skill:
    skill_id: str
    name: str
    creator: str
    price_cents: int
    version: int
    code_hash: str
    factory: object = field(repr=False)
    licensed: bool = False
    revoked: bool = False
    exam_score: float | None = None
    reputation: float | None = None
    rentals: int = 0
    successes: int = 0
    # Hash of the exact code that passed an exam. The market re-checks the
    # factory against this on every rental: swapping code after licensing
    # suspends the license until the new code passes a fresh exam.
    licensed_code_hash: str | None = None
    licensed_workloads: set = field(default_factory=set)
    exam_scores: dict = field(default_factory=dict)

    def suspend_license(self) -> None:
        """Drop every workload license (code swap, cheat, reputation collapse)."""
        self.licensed = False
        self.licensed_workloads.clear()
        self.licensed_code_hash = None


class SkillRegistry:
    def __init__(self):
        self._skills: dict[str, Skill] = {}
        self._counter = 0

    def publish(self, name: str, creator: str, price_cents: int, factory) -> Skill:
        name = _validate_identity(name, "name")
        creator = _validate_identity(creator, "creator")
        price_cents = validate_price_cents(price_cents)
        if not callable(factory):
            raise ValueError("factory must be callable (a policy class)")
        if any(
            s.name.casefold() == name.casefold() and not s.revoked
            for s in self._skills.values()
        ):
            raise ValueError(f"skill {name!r} already published; publish a new version")
        self._counter += 1
        skill = Skill(
            skill_id=f"skill-{self._counter:03d}",
            name=name,
            creator=creator,
            price_cents=price_cents,
            version=1,
            code_hash=policy_code_hash(factory),
            factory=factory,
        )
        self._skills[skill.skill_id] = skill
        return skill

    def publish_new_version(
        self, skill_id: str, factory, price_cents: int | None = None, *, creator: str
    ) -> Skill:
        old = self.get(skill_id)
        if creator != old.creator:
            raise PermissionError("only the creator can publish a new version")
        if old.revoked:
            raise ValueError("cannot version a revoked skill")
        if not callable(factory):
            raise ValueError("factory must be callable (a policy class)")
        price = old.price_cents if price_cents is None else validate_price_cents(price_cents)
        old.revoked = True
        old.suspend_license()
        self._counter += 1
        skill = Skill(
            skill_id=f"skill-{self._counter:03d}",
            name=old.name,
            creator=old.creator,
            price_cents=price,
            version=old.version + 1,
            code_hash=policy_code_hash(factory),
            factory=factory,
        )
        self._skills[skill.skill_id] = skill
        return skill

    def revoke(self, skill_id: str, creator: str) -> Skill:
        skill = self.get(skill_id)
        if creator != skill.creator:
            raise PermissionError("only the creator can revoke this skill")
        skill.revoked = True
        skill.suspend_license()
        return skill

    def get(self, skill_id: str) -> Skill:
        try:
            return self._skills[skill_id]
        except KeyError:
            raise KeyError(f"unknown skill {skill_id!r}") from None

    def all(self) -> list[Skill]:
        return list(self._skills.values())

    def licensed_skills(self) -> list[Skill]:
        return [s for s in self._skills.values() if s.licensed and not s.revoked]
