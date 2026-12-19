#!/usr/bin/env python3
"""GhostHands deterministic demo: teach -> validate -> license -> royalties."""

from ghosthands import DELIVERY_TASK, GhostHands
from ghosthands.teachers import (
    beginner_demo,
    bot_demo,
    expert_demo,
    plagiarist_demo,
)


def main() -> None:
    gh = GhostHands()
    task = DELIVERY_TASK
    teachers = [
        ("expert-ana", expert_demo(task)),
        ("beginner-bima", beginner_demo(task)),
        ("bot-cheater", bot_demo(task)),
        ("plagiarist-cici", plagiarist_demo(task)),
    ]
    print("=== GhostHands: human teachers vs validator ===")
    print(f"Task {task.task_id} (pick up the object, deliver it, smoothly)\n")
    for teacher_id, actions in teachers:
        v = gh.submit(teacher_id, task, actions)
        status = "ACCEPTED" if v.accepted else "REJECTED"
        print(
            f"{teacher_id:<16} score {v.score:5.1f}/100  {status:<8} "
            f"{v.components}  {';'.join(v.reasons)}"
        )

    print(f"\nDataset v{gh.version}: {len(gh.entries)} licensed demonstrations")
    for e in gh.entries:
        print(f"  {e.demo_id}  {e.teacher_id:<16} quality {e.score}")

    print("\n=== Robot companies license the dataset ===")
    for buyer, price in [("robotco-alpha", 12_000), ("robotco-beta", 12_000),
                         ("model-lab-gamma", 30_000)]:
        lic = gh.license_dataset(buyer, price)
        roy = ", ".join(f"{t} ${c/100:.2f}" for t, c in sorted(lic.royalties.items()))
        print(
            f"{buyer:<16} paid ${price/100:.2f} -> teachers [{roy}] "
            f"validators ${lic.validator_cents/100:.2f} subnet ${lic.subnet_cents/100:.2f}"
        )

    print("\n=== Teacher earnings & reputation ===")
    for teacher_id, _ in teachers:
        print(
            f"{teacher_id:<16} earned ${gh.earnings_cents.get(teacher_id, 0)/100:6.2f}  "
            f"reputation {gh.reputation.get(teacher_id, 50.0):.1f}"
        )


if __name__ == "__main__":
    main()
