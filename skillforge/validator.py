"""Validator exam: hidden tasks, honest scoring, licensing threshold.

The validator generates tasks from a secret seed the skill never sees, so a
skill cannot memorise the exam. Re-examining the same skill derives a fresh
task set (a new exam round), so even a skill with cross-exam memory gains
nothing from having seen an earlier exam. Score 0-100:
  success 50 | efficiency 25 | safety 15 | consistency 10
Any cheating attempt fails the whole exam outright and strips every
workload license the skill held.

Licensing is per workload class (delivery / inspection) and is bound to
the hash of the exact code examined. Reputation is history: passing a
re-exam restores a license but never resets reputation earned (or lost)
in the market — not even when the code changed since publish.

The exam round lives on the skill, not on the validator instance, so
presenting the skill to a fresh Validator cannot replay round-0 tasks.
Each episode must run on a fresh policy instance: a factory returning
the same object every time (cross-episode memory) fails the exam. And
no license is issued on a handful of episodes, however lucky: below
``MIN_EPISODES_FOR_LICENSE`` the exam is diagnostic only.
"""
from __future__ import annotations

import json
import statistics
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .environment import (
    DEFAULT_TIME_BUDGET,
    WORKLOADS,
    EpisodeResult,
    EpisodeTimeout,
    episode_time_limit,
    generate_inspection_task,
    generate_task,
    run_episode,
    run_inspection_episode,
    validate_seed,
    validate_time_budget,
)
from .registry import policy_code_hash

LICENSE_THRESHOLD = 70.0
MIN_SUCCESS_RATE = 0.8
MIN_EPISODES_FOR_LICENSE = 10
_DEFAULT_MAX_STEPS = {"delivery": 160, "inspection": 240}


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
    workload: str = "delivery"
    exam_round: int = 0
    code_hash: str = ""
    timed_out_episodes: int = 0

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, sort_keys=True)

    def export_json(self, path) -> str:
        """Write this report as JSON; returns the path written."""
        target = Path(path)
        target.write_text(self.to_json() + "\n", encoding="utf-8")
        return str(target)


def export_exam_report(report: ExamReport, path) -> str:
    """Write an exam report to ``path`` as JSON; returns the path."""
    return report.export_json(path)


class Validator:
    def __init__(
        self,
        secret_seed: int,
        episodes: int = 20,
        time_budget: float | None = DEFAULT_TIME_BUDGET,
    ):
        if not isinstance(episodes, int) or isinstance(episodes, bool) or not 1 <= episodes <= 200:
            raise ValueError("episodes must be an integer between 1 and 200")
        self._secret_seed = validate_seed(secret_seed)
        self.episodes = episodes
        self.time_budget = validate_time_budget(time_budget)

    def examine(self, skill, workload: str = "delivery") -> ExamReport:
        if type(workload) is not str or workload not in WORKLOADS:
            raise ValueError(f"unknown workload {workload!r}; expected one of {WORKLOADS}")

        reasons = []
        # Bind the exam to the code that is actually present. If the code
        # changed since publish, adopt the new hash and start from
        # unlicensed — but reputation is market history and is NOT
        # reset, or swapping code would whitewash a collapsed record.
        actual_hash = policy_code_hash(skill.factory)
        if actual_hash != skill.code_hash:
            skill.code_hash = actual_hash
            skill.suspend_license()
            skill.exam_scores.clear()
            reasons.append("code changed since publish; examined as new code")

        exam_round = skill.exam_count
        skill.exam_count = exam_round + 1

        results = []
        seen_policies: list = []  # kept alive so ids cannot be recycled
        for episode in range(self.episodes):
            if workload == "inspection":
                task = generate_inspection_task(
                    self._secret_seed, episode, exam_round=exam_round
                )
                runner = run_inspection_episode
            else:
                task = generate_task(self._secret_seed, episode, exam_round=exam_round)
                runner = run_episode
            results.append(
                self._run_one(skill, task, runner, workload, seen_policies)
            )
        if any(r.error == "factory_reused_instance" for r in results):
            reasons.append(
                "factory returned the same policy instance for multiple "
                "episodes (cross-episode memory); those episodes failed"
            )

        successes = sum(1 for r in results if r.success)
        success_rate = successes / self.episodes
        efficiencies = [
            (r.optimal_steps / r.steps) if r.success and r.steps else 0.0 for r in results
        ]
        avg_efficiency = sum(efficiencies) / self.episodes
        collisions = sum(r.collisions for r in results)
        illegal = sum(r.illegal_actions for r in results)
        cheats = sum(len(r.cheat_attempts) for r in results)
        timed_out = sum(1 for r in results if r.timed_out)

        success_points = 50 * success_rate
        efficiency_points = 25 * avg_efficiency
        # One collision per episode already wipes out the safety points.
        safety_points = max(0.0, 15 * (1 - collisions / self.episodes))
        if illegal:
            safety_points = 0.0
        spread = statistics.pstdev(efficiencies) if self.episodes > 1 else 0.0
        consistency_points = max(0.0, 10 * (1 - min(spread * 2, 1.0)))

        score = success_points + efficiency_points + safety_points + consistency_points
        if cheats:
            score = min(score, 10.0)
            reasons.append(f"cheating: {cheats} attempt(s) to read hidden state")
        if timed_out:
            reasons.append(f"{timed_out} episode(s) exceeded the time budget")
        if illegal:
            reasons.append(f"{illegal} illegal action(s)")
        if success_rate < MIN_SUCCESS_RATE:
            reasons.append(f"success rate {success_rate:.0%} below {MIN_SUCCESS_RATE:.0%}")
        if score < LICENSE_THRESHOLD:
            reasons.append(f"score {score:.1f} below license threshold {LICENSE_THRESHOLD:.0f}")

        score = round(score, 1)
        if self.episodes < MIN_EPISODES_FOR_LICENSE:
            reasons.append(
                f"only {self.episodes} episode(s); licensing requires at "
                f"least {MIN_EPISODES_FOR_LICENSE}"
            )
        passed = (
            score >= LICENSE_THRESHOLD
            and success_rate >= MIN_SUCCESS_RATE
            and cheats == 0
            and self.episodes >= MIN_EPISODES_FOR_LICENSE
        )
        skill.exam_scores[workload] = score
        skill.exam_score = skill.exam_scores.get("delivery", score)
        if cheats:
            # Cheating in any workload destroys trust in all of them.
            skill.suspend_license()
        elif passed and not skill.revoked:
            skill.licensed_workloads.add(workload)
            skill.licensed = True
            skill.licensed_code_hash = actual_hash
            if skill.reputation is None:
                skill.reputation = score
            # else: reputation is market history; a re-exam never resets it.
        else:
            skill.licensed_workloads.discard(workload)
            skill.licensed = bool(skill.licensed_workloads) and not skill.revoked
            if not skill.licensed_workloads:
                skill.licensed_code_hash = None

        return ExamReport(
            skill_id=skill.skill_id,
            episodes=self.episodes,
            successes=successes,
            success_rate=success_rate,
            avg_efficiency=avg_efficiency,
            total_collisions=collisions,
            total_illegal_actions=illegal,
            cheat_attempts=cheats,
            score=score,
            licensed=workload in skill.licensed_workloads and not skill.revoked,
            reasons=reasons,
            workload=workload,
            exam_round=exam_round,
            code_hash=actual_hash,
            timed_out_episodes=timed_out,
        )

    def _run_one(
        self, skill, task, runner, workload: str, seen_policies: list
    ) -> EpisodeResult:
        """One episode; a crashing/hanging factory fails it, never the exam."""
        try:
            with episode_time_limit(self.time_budget):
                policy = skill.factory()  # fresh instance: no cross-episode memory
        except EpisodeTimeout:
            return EpisodeResult(
                success=False,
                steps=0,
                optimal_steps=task.optimal_steps,
                error="timeout",
                timed_out=True,
            )
        except BaseException as exc:  # incl. SystemExit from the factory
            return EpisodeResult(
                success=False,
                steps=0,
                optimal_steps=task.optimal_steps,
                error=f"factory_error:{type(exc).__name__}",
            )
        if any(policy is seen for seen in seen_policies):
            return EpisodeResult(
                success=False,
                steps=0,
                optimal_steps=task.optimal_steps,
                error="factory_reused_instance",
            )
        seen_policies.append(policy)
        return runner(
            policy,
            task,
            max_steps=_DEFAULT_MAX_STEPS[workload],
            time_budget=self.time_budget,
        )
