#!/usr/bin/env python3
"""RoboPassport demo: honest work vs attacks, key rotation, checkpoints,
and offline proof verification.

Deterministic, standard library only. Run: python3 demo.py
"""
import tempfile
from pathlib import Path

from robopassport import (IdentityRegistry, SpendingPolicy, Validator,
                          WarehouseRobot, export_proof, load_proof_file,
                          verify_proof, write_proof_file)
from robopassport.identity import sign
from robopassport.memory import GENESIS_HASH, episode_hash, tampered

CATEGORY_LIMITS = {"delivery": 50, "inspection": 20}
OLD_SECRET = b"demo-secret-robot-01-v1"


def make_policy():
    return SpendingPolicy("owner-01", per_task_limit=30, daily_limit=80,
                          category_daily_limits=dict(CATEGORY_LIMITS))


def build_world():
    registry = IdentityRegistry()
    registry.register("robot-01", "owner-01", secret=OLD_SECRET)
    registry.register("robot-02", "owner-01", secret=b"demo-secret-robot-02")
    # Miner-side policy and validator-side mirror policy are separate
    # objects with identical limits, as they would be on a real subnet
    # (where the policy itself lives on-chain).
    robot = WarehouseRobot("robot-01", registry, make_policy(), checkpoint_every=2)
    validator = Validator(registry, {"robot-01": make_policy(),
                                     "robot-02": make_policy()})
    return registry, robot, validator


def show(label, result):
    verdict = "ACCEPTED" if result.accepted else "REJECTED"
    reasons = "; ".join(result.reasons) if result.reasons else "-"
    print(f"{label:<34} score={result.score:>3}  {verdict:<8}  {reasons}")


def main() -> None:
    registry, robot, validator = build_world()
    print("RoboPassport demo — Robot Identity and Memory subnet prototype")
    print("Validator acceptance threshold: 70/100")
    print("Policy: per-task 30, daily 80, delivery/day 50, inspection/day 20\n")

    print("== Honest work (delivery + inspection, checkpoint every 2) ==")
    episodes = [
        robot.run_task("task-1", "box-A", shelf=(2, 3), drop=(5, 3)),
        robot.run_task("task-2", "box-B", shelf=(5, 6), drop=(1, 6)),
        robot.run_task("task-3", "box-C", shelf=(1, 1), drop=(4, 1)),
        robot.run_inspection("task-4", zone=(4, 4)),
    ]
    for ep in episodes:
        show(f"honest {ep.episode_id} [{ep.category}]", validator.validate(ep))
    print(f"checkpoints signed at seq: "
          f"{[cp.upto_seq for cp in robot.chain.checkpoints]}")

    print("\n== Attacks ==")
    # 1. Tamper: rewrite the outcome after signing.
    forged = tampered(episodes[0], episode_id="robot-01-ep900",
                      nonce="nonce-forged-900",
                      outcome={"status": "delivered", "item": "gold-bar",
                               "drop": [5, 3]})
    show("attack: tampered outcome", validator.validate(forged))

    # 2. Replay: resubmit an already accepted episode.
    show("attack: replay episode", validator.validate(episodes[1]))

    # 3. Cross-robot replay: robot-01's episode claimed as robot-02's.
    stolen = tampered(episodes[0], robot_id="robot-02", seq=1,
                      prev_hash=GENESIS_HASH)
    show("attack: cross-robot replay", validator.validate(stolen))

    # 4. Over-limit: craft a signed episode claiming spend above the cap.
    greedy = robot.run_task("task-5", "box-D", shelf=(4, 4), drop=(9, 9),
                            spend_units=99)
    greedy.outcome = {"status": "delivered", "item": "box-D", "drop": [9, 9]}
    greedy.sensor_summary = dict(greedy.sensor_summary, gripper="closed")
    greedy.prev_hash = validator.head_for("robot-01")
    greedy.signature = registry.sign_payload("robot-01", greedy.signing_payload())
    show("attack: over-limit spend", validator.validate(greedy))

    # 5. Revoked identity: owner revokes robot-02, robot keeps submitting.
    robot2 = WarehouseRobot("robot-02", registry, make_policy())
    ep2 = robot2.run_task("task-9", "box-Z", shelf=(1, 2), drop=(3, 2))
    registry.revoke("robot-02", "owner-01")
    show("attack: revoked identity", validator.validate(ep2))

    print("\n== Key rotation mid-chain ==")
    registry.rotate_key("robot-01", "owner-01",
                        new_secret=b"demo-secret-robot-01-v2")
    ep5 = robot.run_task("task-6", "box-E", shelf=(4, 4), drop=(6, 4))
    show(f"honest {ep5.episode_id} [key v{ep5.key_version}]", validator.validate(ep5))
    # Attacker holding the compromised old key tries to extend the chain.
    stale = tampered(ep5, episode_id="robot-01-ep901", nonce="nonce-stale-901",
                     task_id="task-901", seq=6, prev_hash=episode_hash(ep5),
                     key_version=1)
    stale.signature = sign(OLD_SECRET, stale.signing_payload())
    show("attack: stale key after rotation", validator.validate(stale))
    ep6 = robot.run_task("task-7", "box-F", shelf=(6, 6), drop=(6, 8))
    show(f"honest {ep6.episode_id} [key v{ep6.key_version}]", validator.validate(ep6))
    episodes += [ep5, ep6]

    print("\n== Offline proof export + third-party verification ==")
    bundle = export_proof(robot.chain, registry, policy=make_policy())
    with tempfile.TemporaryDirectory() as tmp:
        path = write_proof_file(bundle, Path(tmp) / "robopassport-proof.json")
        loaded = load_proof_file(path)
    # The verifier pins the public identity record and receives key
    # material out-of-band (prototype HMAC caveat; Ed25519 needs only
    # the public key). The bundle itself contains no secret.
    result = verify_proof(loaded, registry.export_identity("robot-01"),
                          registry.export_verification_keys("robot-01"),
                          policy=make_policy())
    print(f"proof bundle: {loaded['episode_count']} episodes, "
          f"{len(loaded['checkpoints'])} checkpoints, "
          f"head {loaded['head_hash'][:12]}...")
    print(f"offline verification: valid={result.valid} "
          f"episodes_checked={result.episodes_checked} "
          f"checkpoints_checked={result.checkpoints_checked} "
          f"policy_checked={result.policy_checked} "
          f"spend_by_category={result.total_spend_by_category}")

    print("\n== Fresh validator resumes from checkpoint ==")
    checkpoint = robot.chain.checkpoints[1]  # seq 4, signed with key v1
    fresh = Validator(registry, {"robot-01": make_policy()})
    # Pre-rotation anchor: seeding requires an explicit trust decision.
    fresh.seed_from_checkpoint(checkpoint, allow_historical=True)
    print(f"seeded from checkpoint seq={checkpoint.upto_seq} "
          f"spent_today={checkpoint.spent_today} "
          f"by_category={checkpoint.spent_by_category}")
    show(f"resumed {ep5.episode_id}", fresh.validate(ep5))
    show(f"resumed {ep6.episode_id}", fresh.validate(ep6))

    print("\nHonest episodes score 100 and advance the chain; every attack")
    print("is rejected below the threshold with a named reason; the full")
    print("history (spanning a key rotation) verifies offline from the")
    print("exported proof, and a fresh validator resumes from a checkpoint.")


if __name__ == "__main__":
    main()
