"""Skill registry: publish, version, revoke, license.

A skill is a robot policy offered for rent. Publishing records who made it,
what one execution costs, and a hash of the policy code so the exact code
that passed the validator exam is the code robots rent. Only the creator
can publish a new version of, or revoke, their own skill.

Identity here is a plain string — the prototype has no authentication;
production binds creator/renter/validator to signed subnet identities.
Identities compare case-insensitively everywhere (``Miner-Bima`` is
``miner-bima``), so case variants cannot disguise self-dealing, and
invisible/format characters are rejected so names cannot be spoofed
with zero-width lookalikes.

Reputation and exam history belong to the skill name + creator, not to
one code version: publishing a new version (or republishing after a
revoke) inherits them, so a collapsed reputation cannot be whitewashed
by reissuing the same skill.
"""
from __future__ import annotations

import hashlib
import inspect
import types
import unicodedata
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


MAX_IDENTITY_LENGTH = 128


def validate_identity(value, field_name: str) -> str:
    """Return the stripped identity, or raise for spoofable/absurd ones.

    Rejects empty, over-long, and control/format/surrogate characters
    (zero-width joiners, bidi overrides, NULs): ``"Sorter\\u200b"`` must
    not pass as a different skill from ``"Sorter"``.
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"needs a non-empty {field_name}")
    value = value.strip()
    if len(value) > MAX_IDENTITY_LENGTH:
        raise ValueError(f"{field_name} exceeds {MAX_IDENTITY_LENGTH} characters")
    if any(unicodedata.category(ch).startswith("C") for ch in value):
        raise ValueError(f"{field_name} contains invisible or control characters")
    return value


def identity_key(value: str) -> str:
    """Canonical comparison key: identities are case-insensitive."""
    return value.strip().casefold()


def _fingerprint(value, depth: int = 0) -> str:
    """Deterministic repr of primitive data; type name for anything else.

    Never includes memory addresses, so the same code hashes identically
    on every call within a process.
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        return repr(value)
    if depth > 4:
        return f"<{type(value).__qualname__}>"
    if isinstance(value, (tuple, list)):
        return "(" + ",".join(_fingerprint(v, depth + 1) for v in value) + ")"
    if isinstance(value, (set, frozenset)):
        return "{" + ",".join(sorted(_fingerprint(v, depth + 1) for v in value)) + "}"
    if isinstance(value, dict):
        items = sorted(
            (_fingerprint(k, depth + 1), _fingerprint(v, depth + 1))
            for k, v in value.items()
        )
        return "{" + ",".join(f"{k}:{v}" for k, v in items) + "}"
    if isinstance(value, types.CodeType):
        return (
            f"code({value.co_code.hex()},{_fingerprint(value.co_consts, depth + 1)},"
            f"{value.co_names!r})"
        )
    return f"<{type(value).__module__}.{type(value).__qualname__}>"


def _function_fingerprint(fn) -> str:
    parts = [_fingerprint(fn.__code__)]
    parts.append(_fingerprint(fn.__defaults__))
    parts.append(_fingerprint(fn.__kwdefaults__))
    if fn.__closure__:
        cells = []
        for cell in fn.__closure__:
            try:
                cells.append(cell.cell_contents)
            except ValueError:  # empty cell
                cells.append(None)
        parts.append(_fingerprint(tuple(cells)))
    # Primitive globals the function reads (module-level constants and
    # tables) are part of its behaviour: tweaking one must change the hash.
    referenced = {
        name: fn.__globals__[name]
        for name in fn.__code__.co_names
        if name in fn.__globals__
    }
    parts.append(_fingerprint(referenced))
    return "|".join(parts)


def policy_code_hash(factory) -> str:
    """Hash the policy code that will actually run.

    Source text alone is not enough: monkeypatching ``PathfinderPro.act``
    or tweaking a class attribute after licensing leaves the source file
    untouched. So the hash also covers, for every attribute in the class
    MRO, function bytecode/constants/defaults/closure/primitive globals
    and primitive class attributes — plus a callable factory instance's
    own primitive state. Swapping any of it after the exam changes the
    hash and suspends the license at rental time.
    """
    target = factory if inspect.isclass(factory) else type(factory)
    try:
        source = inspect.getsource(target)
    except (OSError, TypeError):
        source = f"{target.__module__}.{target.__qualname__}"
    attrs: dict[str, object] = {}
    for klass in reversed(target.__mro__):
        if klass is object:
            continue
        for name, value in vars(klass).items():
            if name not in ("__dict__", "__weakref__"):
                attrs[name] = value
    parts = [source]
    for name in sorted(attrs):
        value = attrs[name]
        if isinstance(value, (classmethod, staticmethod)):
            value = value.__func__
        elif isinstance(value, property) and value.fget is not None:
            value = value.fget
        if isinstance(value, types.FunctionType):
            parts.append(f"{name}={_function_fingerprint(value)}")
        else:
            parts.append(f"{name}={_fingerprint(value)}")
    if not inspect.isclass(factory):
        parts.append(f"instance={_fingerprint(getattr(factory, '__dict__', {}))}")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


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
    # Exams ever taken (any validator instance, any version of this
    # skill). The next exam round derives from this, so handing the
    # skill to a fresh Validator cannot replay memorised round-0 tasks.
    exam_count: int = 0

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
        name = validate_identity(name, "name")
        creator = validate_identity(creator, "creator")
        price_cents = validate_price_cents(price_cents)
        if not callable(factory):
            raise ValueError("factory must be callable (a policy class)")
        same_name = [
            s for s in self._skills.values() if identity_key(s.name) == identity_key(name)
        ]
        if any(not s.revoked for s in same_name):
            raise ValueError(f"skill {name!r} already published; publish a new version")
        if any(identity_key(s.creator) != identity_key(creator) for s in same_name):
            # A revoked name stays its creator's: nobody else may
            # republish it and inherit the name's identity.
            raise ValueError(f"skill name {name!r} was already used by another creator")
        # Same creator republishing after a revoke inherits the history:
        # reputation, rental record and exam count cannot be whitewashed.
        prior = max(same_name, key=lambda s: s.version, default=None)
        self._counter += 1
        skill = Skill(
            skill_id=f"skill-{self._counter:03d}",
            name=name,
            creator=creator,
            price_cents=price_cents,
            version=prior.version + 1 if prior else 1,
            code_hash=policy_code_hash(factory),
            factory=factory,
            reputation=prior.reputation if prior else None,
            rentals=prior.rentals if prior else 0,
            successes=prior.successes if prior else 0,
            exam_count=prior.exam_count if prior else 0,
        )
        self._skills[skill.skill_id] = skill
        return skill

    def publish_new_version(
        self, skill_id: str, factory, price_cents: int | None = None, *, creator: str
    ) -> Skill:
        old = self.get(skill_id)
        if identity_key(validate_identity(creator, "creator")) != identity_key(old.creator):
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
            # History carries over: a new version must re-earn its
            # license by exam, but it cannot shed a collapsed
            # reputation or replay memorised exam rounds.
            reputation=old.reputation,
            rentals=old.rentals,
            successes=old.successes,
            exam_count=old.exam_count,
        )
        self._skills[skill.skill_id] = skill
        return skill

    def revoke(self, skill_id: str, creator: str) -> Skill:
        skill = self.get(skill_id)
        if identity_key(validate_identity(creator, "creator")) != identity_key(
            skill.creator
        ):
            raise PermissionError("only the creator can revoke this skill")
        skill.revoked = True
        skill.suspend_license()
        return skill

    def get(self, skill_id: str) -> Skill:
        # Type check first: an unhashable/hostile id is simply unknown,
        # never hashed or compared.
        if type(skill_id) is not str or skill_id not in self._skills:
            raise KeyError(f"unknown skill {skill_id!r}")
        return self._skills[skill_id]

    def all(self) -> list[Skill]:
        return list(self._skills.values())

    def licensed_skills(self) -> list[Skill]:
        return [s for s in self._skills.values() if s.licensed and not s.revoked]
