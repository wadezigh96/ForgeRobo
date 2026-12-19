#!/usr/bin/env python3
"""SkillForge demo: publish 3 skills -> hidden validator exams (delivery +
shelf inspection) -> rentals -> leaderboard.

Deterministic: same output on every run. Standard library only.
Run: python3 demo.py
"""
from skillforge import (
    CheatBot,
    GreedyBot,
    PathfinderPro,
    RentalMarket,
    SkillRegistry,
    Validator,
    leaderboard,
)


def money(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def print_exam(registry_skills, validator, workload, title):
    print(f"\n{title}")
    for skill in registry_skills:
        report = validator.examine(skill, workload=workload)
        verdict = "LICENSED" if report.licensed else "REJECTED"
        print(
            f"   {skill.name:<16} score {report.score:5.1f}/100  "
            f"success {report.successes}/{report.episodes}  "
            f"collisions {report.total_collisions}  cheat attempts {report.cheat_attempts}  "
            f"-> {verdict}"
        )
        for reason in report.reasons:
            print(f"      - {reason}")


def main() -> None:
    registry = SkillRegistry()
    print("=" * 72)
    print("SkillForge — the hidden-exam licensing gate for robot skills (Konnex subnet prototype)")
    print("=" * 72)

    print("\n1) Miners publish skills")
    greedy = registry.publish("GreedySorter", "miner-ana", 40, GreedyBot)
    pro = registry.publish("PathfinderPro", "miner-bima", 120, PathfinderPro)
    cheat = registry.publish("OmniscientBot", "miner-citra", 200, CheatBot)
    skills = (greedy, pro, cheat)
    for skill in skills:
        print(
            f"   {skill.name:<16} by {skill.creator:<12} "
            f"{money(skill.price_cents)}/execution  code {skill.code_hash[:12]}…"
        )

    validator = Validator(secret_seed=20261220, episodes=20)
    print_exam(
        skills,
        validator,
        "delivery",
        "2) Validator exam — 20 hidden delivery tasks (secret seed)",
    )
    print_exam(
        skills,
        validator,
        "inspection",
        "3) Second workload — 20 hidden shelf-inspection tasks "
        "(visit every checkpoint)",
    )
    print(
        f"   {pro.name} is now licensed for: "
        f"{', '.join(sorted(pro.licensed_workloads))} "
        f"(delivery {pro.exam_scores['delivery']:.1f}, "
        f"inspection {pro.exam_scores['inspection']:.1f})"
    )

    print("\n4) Robots try to rent skills")
    market = RentalMarket(registry)
    for skill in (greedy, cheat):
        try:
            market.rent_and_execute(skill.skill_id, "warehouse-robot-7", "validator-1", True)
            print(f"   {skill.name}: rented (BUG — should be impossible)")
        except ValueError as exc:
            print(f"   {skill.name}: rental refused — {exc}")

    print(f"\n5) 20 paid executions of the licensed skill ({pro.name})")
    # Deterministic outcome pattern: 18 successes, 2 failures.
    outcomes = [True] * 9 + [False] + [True] * 9 + [False]
    for i, success in enumerate(outcomes, 1):
        entry = market.rent_and_execute(
            pro.skill_id, f"warehouse-robot-{i % 5 + 1}", "validator-1", success
        )
        print(
            f"   #{i:>2} {'success' if success else 'FAILURE'}  "
            f"paid {money(entry.price_cents)}  "
            f"creator {money(entry.creator_cents)} / validator {money(entry.validator_cents)}"
            f" / subnet {money(entry.subnet_cents)}  reputation {entry.reputation_after:.1f}"
        )

    print("\n6) Leaderboard (60% exam + 40% live reputation)")
    print(
        f"   {'#':<3} {'skill':<16} {'exam':>6} {'reputation':>11} "
        f"{'combined':>9} {'licensed':>9} {'rentals':>8}"
    )
    for entry in leaderboard(registry):
        rep = f"{entry.reputation:.1f}" if entry.reputation is not None else "-"
        print(
            f"   {entry.rank:<3} {entry.name:<16} {entry.exam_score:>6.1f} "
            f"{rep:>11} {entry.combined_score:>9.1f} "
            f"{'yes' if entry.licensed else 'no':>9} {entry.rentals:>8}"
        )
    print("\n   Royalty balances")
    for account, cents in sorted(market.balances.items()):
        print(f"   {account:<24} {money(cents)}")
    print(f"   {'total paid':<24} {money(market.total_paid_cents())}")
    print("\nOnly the skill that truly works earned money. That is the subnet.")


if __name__ == "__main__":
    main()
