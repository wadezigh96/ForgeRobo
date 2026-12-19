"""Integration proof: RoboPassport identity anchors SkillForge + GhostHands,
and every prototype emits Konnex-shaped records via the bridge."""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # repo root in ForgeRobo layout
for sub in ("", "ghosthands", "robopassport", "konnex-bridge"):
    p = str(ROOT / sub) if sub else str(ROOT)
    # local dev layout fallback
    alt = {"": ROOT, "ghosthands": Path.home()/"workspace/ghosthands",
           "robopassport": Path.home()/"workspace/robopassport",
           "konnex-bridge": Path.home()/"workspace/konnex-bridge"}[sub]
    for cand in (p, str(alt), str(Path.home()/"workspace/skillforge")):
        if cand not in sys.path:
            sys.path.insert(0, cand)

import konnex_bridge as kb
from robopassport import IdentityRegistry, SpendingPolicy, Validator as RPValidator, WarehouseRobot
from skillforge import PathfinderPro, RentalMarket, SkillRegistry, Validator as SFValidator
from ghosthands import DELIVERY_TASK, GhostHands
from ghosthands.teachers import expert_demo

class TestConnected(unittest.TestCase):
    def setUp(self):
        self.registry = IdentityRegistry()
        ident = self.registry.register("robot-01", "owner-01", secret=b"integration-secret-01")
        self.anchor = kb.identity_anchor("robot-01", ident.fingerprint, "owner-01")

    def test_identity_anchor_shared(self):
        self.assertEqual(len(self.anchor["anchor_hash"]), 64)
        with self.assertRaises(ValueError):
            kb.identity_anchor("", "", "owner-01")

    def test_skillforge_exam_to_popw_and_weights(self):
        reg = SkillRegistry()
        skill = reg.publish("PathfinderPro", "miner-bima", 120, PathfinderPro)
        report = SFValidator(secret_seed=7, episodes=5).examine(skill, workload="delivery")
        bundle = kb.popw_bundle(subnet="skillforge",
            task_instruction={"workload": "delivery", "skill": skill.name},
            policy_trace=[f"exam:{report.episodes} episodes"],
            sensor_bundle={"collisions": report.total_collisions},
            validator_score=report.score, identity=self.anchor)
        self.assertEqual(bundle["identity_anchor"], self.anchor["anchor_hash"])
        w = kb.subnet_weights({"miner-bima": report.score, "miner-ana": 50.0})
        self.assertAlmostEqual(sum(w.values()), 1.0, places=5)

    def test_ghosthands_grading_to_popw(self):
        gh = GhostHands()
        verdict = gh.submit("expert-ana", DELIVERY_TASK, expert_demo(DELIVERY_TASK))
        self.assertTrue(verdict.accepted)
        bundle = kb.popw_bundle(subnet="ghosthands",
            task_instruction={"task": DELIVERY_TASK.task_id},
            policy_trace=expert_demo(DELIVERY_TASK),
            sensor_bundle={"components": verdict.components},
            validator_score=verdict.score, identity=self.anchor)
        self.assertEqual(bundle["subnet"], "ghosthands")

    def test_robopassport_episode_to_popw(self):
        policy = lambda: SpendingPolicy("owner-01", per_task_limit=30, daily_limit=80)
        robot = WarehouseRobot("robot-01", self.registry, policy())
        ep = robot.run_task("task-1", "box-A", shelf=(2, 3), drop=(5, 3))
        result = RPValidator(self.registry, {"robot-01": policy()}).validate(ep)
        self.assertTrue(result.accepted)
        bundle = kb.popw_bundle(subnet="robopassport",
            task_instruction={"task": "task-1"},
            policy_trace=[ep.episode_id], sensor_bundle=dict(ep.sensor_summary),
            validator_score=result.score, identity=self.anchor)
        self.assertEqual(len(bundle["bundle_hash"]), 64)

    def test_escrow_exact_cents_and_contract(self):
        s = kb.escrow_settlement(101, {"creator": 7000, "validator": 2000, "subnet": 1000})
        self.assertEqual(sum(s["payouts_cents"].values()), 101)
        self.assertEqual(s["rail"], "local-fallback")
        c = kb.robot_contract(buyer_anchor=self.anchor, seller="miner-bima",
                              commodity="skill:PathfinderPro", price_cents=120,
                              deadline_blocks=100)
        self.assertEqual(c["buyer_anchor"], self.anchor["anchor_hash"])
        with self.assertRaises(ValueError):
            kb.escrow_settlement(100, {"a": 5000})

    def test_migration_manifest(self):
        m = kb.migration_manifest()
        self.assertIn("phase1_mainnet", m); self.assertIn("phase2_mainnet", m)

if __name__ == "__main__":
    unittest.main()

class TestAntiDoubleDip(unittest.TestCase):
    def test_same_bundle_cannot_earn_twice(self):
        reg = kb.BundleRegistry()
        b = kb.popw_bundle(subnet="skillforge", task_instruction={"t": 1},
                           policy_trace=[], sensor_bundle={}, validator_score=90)
        self.assertTrue(reg.claim(b))
        self.assertFalse(reg.claim(b))
        b2 = dict(b, subnet="ghosthands")
        self.assertFalse(reg.claim(b2))
