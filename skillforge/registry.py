"""Skill registry: publish, version, revoke, license.

A skill is a robot policy offered for rent. Publishing records who made it,
what one execution costs, and a hash of the policy code so the exact code
that passed the validator exam is the code robots rent.
"""
from __future__ import annotations

import hashlib
import inspect
from dataclasses import dataclass, field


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


class SkillRegistry:
    def __init__(self):
        self._skills: dict[str, Skill] = {}
        self._counter = 0

    def publish(self, name: str, creator: str, price_cents: int, factory) -> Skill:
        if not name or not creator:
            raise ValueError("skill needs a name and a creator")
        if not isinstance(price_cents, int) or isinstance(price_cents, bool):
            raise ValueError("price must be an integer number of cents")
        if price_cents <= 0:
            raise ValueError("price must be positive")
        if any(s.name == name and not s.revoked for s in self._skills.values()):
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

    def publish_new_version(self, skill_id: str, factory, price_cents: int | None = None) -> Skill:
        old = self.get(skill_id)
        if old.revoked:
            raise ValueError("cannot version a revoked skill")
        price = old.price_cents if price_cents is None else price_cents
        if not isinstance(price, int) or price <= 0:
            raise ValueError("price must be a positive integer number of cents")
        old.revoked = True
        old.licensed = False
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

    def revoke(self, skill_id: str) -> Skill:
        skill = self.get(skill_id)
        skill.revoked = True
        skill.licensed = False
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
