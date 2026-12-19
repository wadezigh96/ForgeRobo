"""Skill leaderboard: exam score blended with live market reputation.

Combined score = 60% validator exam + 40% reputation. A skill that has
never been rented has reputation equal to its exam score (set at
licensing), so new skills rank on the exam alone; a skill whose real
executions disappoint sinks below skills it once outscored. A rejected
skill has no reputation, so its combined score is 60% of its exam
score. Non-finite scores/reputations (corrupt state) never reach the
board or its JSON export, where NaN would produce invalid JSON.
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

EXAM_WEIGHT = 0.6
REPUTATION_WEIGHT = 0.4


@dataclass
class LeaderboardEntry:
    rank: int
    skill_id: str
    name: str
    creator: str
    exam_score: float
    reputation: float | None
    combined_score: float
    licensed: bool
    licensed_workloads: tuple
    rentals: int
    price_cents: int

    def to_dict(self) -> dict:
        data = asdict(self)
        data["licensed_workloads"] = list(self.licensed_workloads)
        return data


def _finite(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def leaderboard(registry, limit: int | None = None) -> list[LeaderboardEntry]:
    """Rank every examined skill, best combined score first."""
    if limit is not None and (
        not isinstance(limit, int) or isinstance(limit, bool) or limit < 0
    ):
        raise ValueError("limit must be a non-negative integer or None")
    examined = [s for s in registry.all() if _finite(s.exam_score)]

    def reputation(skill):
        return skill.reputation if _finite(skill.reputation) else None

    def combined(skill) -> float:
        rep = reputation(skill)
        reputation_part = REPUTATION_WEIGHT * rep if rep is not None else 0.0
        return round(EXAM_WEIGHT * skill.exam_score + reputation_part, 1)

    examined.sort(key=lambda s: (-combined(s), -s.exam_score, s.name))
    if limit is not None:
        examined = examined[:limit]
    return [
        LeaderboardEntry(
            rank=i,
            skill_id=skill.skill_id,
            name=skill.name,
            creator=skill.creator,
            exam_score=skill.exam_score,
            reputation=reputation(skill),
            combined_score=combined(skill),
            licensed=skill.licensed and not skill.revoked,
            licensed_workloads=tuple(sorted(skill.licensed_workloads)),
            rentals=skill.rentals,
            price_cents=skill.price_cents,
        )
        for i, skill in enumerate(examined, 1)
    ]


def export_leaderboard_json(registry, path, limit: int | None = None) -> str:
    """Write the leaderboard to ``path`` as JSON; returns the path."""
    target = Path(path)
    payload = [entry.to_dict() for entry in leaderboard(registry, limit=limit)]
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return str(target)
