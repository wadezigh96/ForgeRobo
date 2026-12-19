"""Licensed demonstration dataset, royalty market, teacher reputation.

Trust boundary (prototype): identities are canonicalised but not
authenticated, and this ledger is in-process. Public state is exposed
read-only (tuples / mapping proxies / frozen records) so callers
cannot rewrite entries, royalties or reputation through the API;
production needs signed identities and settlement on Konnex rails,
where a fresh-ID sybil and a self-dealing buyer become attributable.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, replace
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping

from .environment import TASKS, Task
from .validator import Verdict, canonical_actions, canonical_id, validate

MAX_PRICE_CENTS = 10_000_000  # $100,000 hard cap per license
MIN_PRICE_CENTS = 100  # $1 floor: dust licenses must not farm reputation
MAX_ENTRIES = 512  # bounds validator plagiarism work per submission


def _split_cents(total: int, weights: dict[str, float | int]) -> dict[str, int]:
    """Largest-remainder split; never creates or destroys a cent.

    Exact rational arithmetic (no float rounding drift), deterministic
    tie-breaking by key, and hostile weights (NaN/inf/negative/bool)
    are rejected instead of producing negative or crashing payouts.
    """
    if isinstance(total, bool) or not isinstance(total, int) or total < 0:
        raise ValueError("invalid_split_total")
    exact: dict[str, Fraction] = {}
    for key, weight in weights.items():
        if isinstance(weight, bool) or not isinstance(weight, (int, float)):
            raise ValueError("invalid_split_weight")
        if isinstance(weight, float) and not math.isfinite(weight):
            raise ValueError("invalid_split_weight")
        if weight < 0:
            raise ValueError("invalid_split_weight")
        exact[key] = Fraction(str(weight)) if isinstance(weight, float) else Fraction(weight)
    weight_sum = sum(exact.values(), Fraction(0))
    if total == 0 or weight_sum <= 0:
        return {k: 0 for k in weights}
    raw = {k: total * w / weight_sum for k, w in exact.items()}
    floors = {k: int(v) for k, v in raw.items()}
    remainder = total - sum(floors.values())
    order = sorted(weights, key=lambda k: (-(raw[k] - floors[k]), k))
    for k in order[:remainder]:
        floors[k] += 1
    return floors


@dataclass(frozen=True)
class Entry:
    demo_id: str
    teacher_id: str
    task_id: str
    actions: tuple[str, ...]
    score: float


@dataclass(frozen=True)
class License:
    buyer: str
    dataset_version: int
    price_cents: int
    royalties: Mapping[str, int]  # teacher_id -> cents
    validator_cents: int
    subnet_cents: int
    dataset_hash: str = ""


class GhostHands:
    """Dataset + market + reputation, in one deterministic ledger."""

    def __init__(self) -> None:
        self._entries: list[Entry] = []
        self._licenses: list[License] = []
        self._reputation: dict[str, float] = {}
        self._earnings_cents: dict[str, int] = {}
        self._version = 0
        self._banned: set[str] = set()
        self._license_keys: set[tuple[str, str]] = set()

    # -- read-only views -----------------------------------------------------
    @property
    def entries(self) -> tuple[Entry, ...]:
        return tuple(self._entries)

    @property
    def licenses(self) -> tuple[License, ...]:
        return tuple(self._licenses)

    @property
    def reputation(self) -> Mapping[str, float]:
        return MappingProxyType(self._reputation)

    @property
    def earnings_cents(self) -> Mapping[str, int]:
        return MappingProxyType(self._earnings_cents)

    @property
    def version(self) -> int:
        return self._version

    def dataset_hash(self) -> str:
        """Hash of the current licensed dataset contents."""
        payload = json.dumps(
            sorted(
                [e.demo_id, e.teacher_id, e.task_id, e.score] for e in self._entries
            ),
            separators=(",", ":"),
        ).encode()
        return hashlib.sha256(payload).hexdigest()

    # -- submission ----------------------------------------------------------
    def submit(self, teacher_id: object, task: object, actions: object) -> Verdict:
        canon_teacher = canonical_id(teacher_id)
        # Only same-task entries are a plagiarism baseline; this also
        # bounds validator work as the dataset grows.
        task_id = task.task_id if isinstance(task, Task) else None
        existing = [
            (e.teacher_id, e.task_id, list(e.actions))
            for e in self._entries
            if e.task_id == task_id
        ]
        verdict = validate(teacher_id, task, actions, existing)
        if canon_teacher is None:
            # No reputation key is ever created for a hostile ID
            # (unhashable IDs previously crashed submit()).
            return verdict
        if canon_teacher in self._banned:
            self._reputation[canon_teacher] = 0.0
            return replace(
                verdict, score=0.0, accepted=False, reasons=("teacher_banned",)
            )
        if verdict.cheat:
            # Caught cheating/plagiarising: reputation collapses, the
            # identity is banned, and any earlier entries are
            # quarantined out of the licensed dataset so they stop
            # earning royalties. (Already-paid royalties are not
            # clawed back in this local ledger.)
            self._reputation[canon_teacher] = 0.0
            self._banned.add(canon_teacher)
            kept = [e for e in self._entries if e.teacher_id != canon_teacher]
            if len(kept) != len(self._entries):
                self._entries = kept
                self._version += 1
            return verdict
        if not isinstance(task, Task) or TASKS.get(task.task_id) != task:
            # Only canonical registered tasks may enter the dataset.
            # A spoofed easy layout reusing a real task_id previously
            # scored 100 and diluted honest teachers' royalties.
            if "invalid_task" not in verdict.reasons:
                verdict = replace(
                    verdict, score=0.0, accepted=False, reasons=("unknown_task",)
                )
            self._penalise(canon_teacher)
            return verdict
        if not verdict.accepted:
            self._penalise(canon_teacher)
            return verdict

        canon_actions = canonical_actions(actions)
        assert canon_actions is not None  # validate() accepted it
        # One best entry per teacher per task: exact replays and
        # variant spam previously multiplied royalty weight and
        # farmed reputation on every resubmission.
        prior = next(
            (
                e
                for e in self._entries
                if e.teacher_id == canon_teacher and e.task_id == task.task_id
            ),
            None,
        )
        if prior is not None and verdict.score <= prior.score:
            return replace(
                verdict,
                accepted=False,
                reasons=("duplicate_demonstration",),
            )
        if prior is None and len(self._entries) >= MAX_ENTRIES:
            return replace(
                verdict, accepted=False, reasons=("dataset_full",)
            )
        entry = Entry(
            demo_id=verdict.demo_id,
            teacher_id=canon_teacher,
            task_id=task.task_id,
            actions=tuple(canon_actions),
            score=verdict.score,
        )
        if prior is None:
            self._entries.append(entry)
            gain = (verdict.score - 50.0) / 5.0
        else:
            self._entries[self._entries.index(prior)] = entry
            # Improvement only: replacing your own demo cannot re-farm
            # the full acceptance reputation gain.
            gain = (verdict.score - prior.score) / 5.0
        self._version += 1
        rep = self._reputation.get(canon_teacher, 50.0)
        self._reputation[canon_teacher] = min(100.0, rep + gain)
        return verdict

    def _penalise(self, teacher_id: str) -> None:
        rep = self._reputation.get(teacher_id, 50.0)
        self._reputation[teacher_id] = max(0.0, rep - 2.0)

    # -- licensing -----------------------------------------------------------
    def contributors(self) -> dict[str, float]:
        """Teacher -> total quality weight in the current dataset."""
        weights: dict[str, float] = {}
        for e in self._entries:
            weights[e.teacher_id] = weights.get(e.teacher_id, 0.0) + e.score
        return weights

    def license_dataset(self, buyer: object, price_cents: object) -> License:
        canon_buyer = canonical_id(buyer)
        if canon_buyer is None:
            raise ValueError("invalid_buyer")
        if isinstance(price_cents, bool) or not isinstance(price_cents, int):
            raise ValueError("price_must_be_integer_cents")
        if price_cents < MIN_PRICE_CENTS:
            raise ValueError("price_below_minimum")
        if price_cents > MAX_PRICE_CENTS:
            raise ValueError("price_above_cap")
        if not self._entries:
            raise ValueError("dataset_empty")
        weights = self.contributors()
        if canon_buyer in weights:
            # A teacher licensing their own dataset would pump
            # reputation and wash royalties; independent buyers only.
            # (Canonical IDs: "ANA"/" ana " no longer bypass this.
            # A fresh-ID sybil buyer needs signed identities to stop.)
            raise ValueError("self_licensing_forbidden")
        dataset_hash = self.dataset_hash()
        license_key = (canon_buyer, dataset_hash)
        if license_key in self._license_keys:
            # Replay: the same buyer re-licensing the identical
            # dataset version previously paid out (and pumped
            # reputation) on every repeat.
            raise ValueError("duplicate_license")
        pools = _split_cents(
            price_cents, {"teachers": 70, "validators": 20, "subnet": 10}
        )
        # Integer score-tenths keep the teacher split exact.
        royalties = _split_cents(
            pools["teachers"],
            {t: int(round(score * 10)) for t, score in weights.items()},
        )
        lic = License(
            buyer=canon_buyer,
            dataset_version=self._version,
            price_cents=price_cents,
            royalties=MappingProxyType(dict(royalties)),
            validator_cents=pools["validators"],
            subnet_cents=pools["subnet"],
            dataset_hash=dataset_hash,
        )
        self._license_keys.add(license_key)
        self._licenses.append(lic)
        # Reputation from a license scales with real money paid and
        # only reaches the +2 cap at $60+; a $1 license is worth
        # ~0.017, and a teacher paid 0 cents gains nothing.
        gain = min(2.0, price_cents / 6000.0)
        for teacher, cents in royalties.items():
            if cents <= 0:
                continue
            self._earnings_cents[teacher] = (
                self._earnings_cents.get(teacher, 0) + cents
            )
            self._reputation[teacher] = min(
                100.0, self._reputation.get(teacher, 50.0) + gain
            )
        return lic
