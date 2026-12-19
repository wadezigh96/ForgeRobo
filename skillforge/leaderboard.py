"""Skill leaderboard: exam score blended with live market reputation.

Combined score = 60% validator exam + 40% reputation. A skill that has
never been rented has reputation equal to its exam score (set at
licensing), so new skills rank on the exam alone; a skill whose real
executions disappoint sinks below skills it once outscored, and a
rejected skill (no reputation) ranks on its exam score only.
"""
from __future__ import annotations

import json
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


def leaderboard(registry, limit: int | None = None) -> list[LeaderboardEntry]:
    """Rank every examined skill, best combined score first."""
    examined = [s for s in registry.all() if s.exam_score is not None]

    def combined(skill) -> float:
        reputation_part = (
            REPUTATION_WEIGHT * skill.reputation if skill.reputation is not None else 0.0
        )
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
            reputation=skill.reputation,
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
