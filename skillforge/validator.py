"""Validator exam: hidden tasks, honest scoring, licensing threshold.

The validator generates tasks from a secret seed the skill never sees, so a
skill cannot memorise the exam. Score 0-100:
  success 50 | efficiency 25 | safety 15 | consistency 10
Any cheating attempt fails the whole exam outright.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field

from .environment import generate_task, run_episode

LICENSE_THRESHOLD = 70.0
MIN_SUCCESS_RATE = 0.8


@dataclass
class ExamReport:
    skill_id: str
    episodes: int
    successes: int
    success_rate: float
    avg_efficiency: float
    total_collisions: int
    total_illegal_actions: int
    cheat_attempts: int
    score: float
    licensed: bool
    reasons: list = field(default_factory=list)


class Validator:
    def __init__(self, secret_seed: int, episodes: int = 20):
        self._secret_seed = secret_seed
        self.episodes = episodes

    def examine(self, skill) -> ExamReport:
        results = []
        for episode in range(self.episodes):
            task = generate_task(self._secret_seed, episode)
            policy = skill.factory()  # fresh instance: no cross-episode memory
            results.append(run_episode(policy, task))

        successes = sum(1 for r in results if r.success)
        success_rate = successes / self.episodes
        efficiencies = [
            (r.optimal_steps / r.steps) if r.success and r.steps else 0.0 for r in results
        ]
        avg_efficiency = sum(efficiencies) / self.episodes
        collisions = sum(r.collisions for r in results)
        illegal = sum(r.illegal_actions for r in results)
        cheats = sum(len(r.cheat_attempts) for r in results)

        success_points = 50 * success_rate
        efficiency_points = 25 * avg_efficiency
        # One collision per episode already wipes out the safety points.
        safety_points = max(0.0, 15 * (1 - collisions / self.episodes))
        if illegal:
            safety_points = 0.0
        spread = statistics.pstdev(efficiencies) if self.episodes > 1 else 0.0
        consistency_points = max(0.0, 10 * (1 - min(spread * 2, 1.0)))

        score = success_points + efficiency_points + safety_points + consistency_points
        reasons = []
        if cheats:
            score = min(score, 10.0)
            reasons.append(f"cheating: {cheats} attempt(s) to read hidden state")
        if illegal:
            reasons.append(f"{illegal} illegal action(s)")
        if success_rate < MIN_SUCCESS_RATE:
            reasons.append(f"success rate {success_rate:.0%} below {MIN_SUCCESS_RATE:.0%}")
        if score < LICENSE_THRESHOLD:
            reasons.append(f"score {score:.1f} below license threshold {LICENSE_THRESHOLD:.0f}")

        licensed = (
            score >= LICENSE_THRESHOLD and success_rate >= MIN_SUCCESS_RATE and cheats == 0
        )
        skill.exam_score = round(score, 1)
        skill.licensed = licensed and not skill.revoked
        if skill.licensed:
            skill.reputation = round(score, 1)
        return ExamReport(
            skill_id=skill.skill_id,
            episodes=self.episodes,
            successes=successes,
            success_rate=success_rate,
            avg_efficiency=avg_efficiency,
            total_collisions=collisions,
            total_illegal_actions=illegal,
            cheat_attempts=cheats,
            score=round(score, 1),
            licensed=skill.licensed,
            reasons=reasons,
        )
