"""Second attack-audit round: regression tests for holes found by probing
beyond the first hardening suite (type confusion crashes, spend-restore
lowering, cross-robot task double-claims, state aliasing/mutation,
simulation state mutation on failure, proof-bundle shape confusion)."""
import copy
import tempfile
import unittest
from pathlib import Path

from robopassport import (IdentityRegistry, SpendingPolicy, Validator,
                          WarehouseRobot, export_proof, load_proof_file,
                          verify_proof)
from robopassport.identity import RobotIdentity
from robopassport.memory import Checkpoint, MemoryChain, checkpoint_hash, tampered

SECRET1 = b"robot-01-secret-v1-long"
CATS = {"delivery": 50, "inspection": 20}


def world(checkpoint_every=None, current_day=None, cats=None):
    registry = IdentityRegistry()
    registry.register("robot-01", "owner-01", secret=SECRET1)
    robot = WarehouseRobot(
        "robot-01", registry,
        SpendingPolicy("owner-01", 30, 80, category_daily_limits=cats),
        checkpoint_every=checkpoint_every)
    validator = Validator(
        registry,
        {"robot-01": SpendingPolicy("owner-01", 30, 80,
                                    category_daily_limits=cats)},
        current_day=current_day)
    return registry, robot, validator


def resign(registry, episode, robot_id="robot-01"):
    episode.signature = registry.sign_payload(robot_id, episode.signing_payload())
    return episode


class TypeConfusionTests(unittest.TestCase):
    def test_unhashable_category_does_not_crash_validator_or_policy(self):
        _, robot, v = world()
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3))
        result = v.validate(tampered(ep, category=["delivery"]))
        self.assertFalse(result.accepted)
        self.assertEqual(result.score, 0)
        self.assertFalse(SpendingPolicy("o", 10, 20).check(1, 1, [])[0])
        self.assertEqual(SpendingPolicy("o", 10, 20).spent_on_category(1, []), 0)

    def test_identity_verify_rejects_wrong_types(self):
        registry, _, _ = world()
        sig = registry.sign_payload("robot-01", b"x")
        self.assertFalse(registry.verify("robot-01", "x", sig))
        self.assertFalse(registry.verify("robot-01", b"x", sig, key_version=True))
        self.assertFalse(registry.verify("robot-01", b"x", sig, key_version=1.0))
        self.assertFalse(registry.verify_historical("robot-01", b"x", sig, True))
        self.assertTrue(registry.verify("robot-01", b"x", sig, key_version=1))

    def test_collisions_bool_or_float_is_not_zero(self):
        registry, robot, v = world()
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3))
        for bad in (False, 0.0):
            forged = resign(registry, tampered(
                ep, sensor_summary=dict(ep.sensor_summary, collisions=bad)))
            self.assertFalse(v.validate(forged).accepted, bad)
        self.assertTrue(v.validate(ep).accepted)

    def test_kill_switch_must_be_bool(self):
        with self.assertRaises(ValueError):
            SpendingPolicy("o", 10, 20, kill_switch="false")
        policy = SpendingPolicy("o", 10, 20)
        with self.assertRaises(ValueError):
            policy.set_kill_switch("o", "false")

    def test_unsafe_ids_rejected(self):
        registry = IdentityRegistry()
        for bad in ("robot\n01", " robot-01", "robot-01 ", "robot/01", ""):
            with self.assertRaises(ValueError, msg=bad):
                registry.register(bad, "owner-01", secret=b"long-enough-secret-1")
        with self.assertRaises(ValueError):
            registry.register("robot-01", "owner 01", secret=b"long-enough-secret-1")
        with self.assertRaises(ValueError):
            SpendingPolicy("owner 01", 10, 20)
        _, robot, v = world()
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3))
        self.assertFalse(v.validate(tampered(ep, episode_id="ep\n1")).accepted)

    def test_nested_payload_budget_rejected(self):
        _, robot, v = world()
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3))
        leaf = ["x" * 512] * 32
        nested = [[leaf] * 32] * 32  # ~16 MB once serialized
        bad = tampered(ep, instruction={
            "type": "pick_and_deliver", "item": "box",
            "shelf": [2, 3], "drop": [5, 3], "nested": nested})
        result = v.validate(bad)
        self.assertFalse(result.accepted)
        self.assertEqual(result.score, 0)


class SpendRestoreTests(unittest.TestCase):
    def test_restore_cannot_lower_recorded_spend(self):
        policy = SpendingPolicy("o", 30, 80, category_daily_limits=dict(CATS))
        self.assertTrue(policy.charge(30, 1, "delivery")[0])
        self.assertTrue(policy.charge(20, 1, "delivery")[0])
        with self.assertRaises(ValueError):
            policy.restore_day_spent(1, 0, {})
        with self.assertRaises(ValueError):
            policy.restore_day_spent(1, 50, {"inspection": 50})
        self.assertEqual(policy.spent_on(1), 50)

    def test_restore_cannot_exceed_category_cap(self):
        policy = SpendingPolicy("o", 30, 80, category_daily_limits=dict(CATS))
        with self.assertRaises(ValueError):
            policy.restore_day_spent(1, 70, {"delivery": 70})
        delivery_only = SpendingPolicy(
            "o", 30, 80, category_daily_limits={"delivery": 50})
        with self.assertRaises(ValueError):
            delivery_only.restore_day_spent(1, 10, {"inspection": 10})


class SybilAndStateTests(unittest.TestCase):
    def test_same_task_cannot_be_claimed_by_second_robot(self):
        registry, robot, v = world()
        registry.register("robot-02", "owner-01", secret=b"robot-02-secret-long")
        v.policies["robot-02"] = SpendingPolicy("owner-01", 30, 80)
        ep1 = robot.run_task("task-1", "box", (2, 3), (5, 3))
        self.assertTrue(v.validate(ep1).accepted)
        robot2 = WarehouseRobot("robot-02", registry, SpendingPolicy("owner-01", 30, 80))
        ep2 = robot2.run_task("task-1", "box", (2, 3), (5, 3))
        result = v.validate(ep2)  # honestly signed, but task already rewarded
        self.assertFalse(result.accepted)
        self.assertFalse(result.checks["anti_replay"])

    def test_identity_snapshot_cannot_unrevoke_or_leak_secret(self):
        registry = IdentityRegistry()
        ident = registry.register("r1", "o1", secret=b"long-enough-secret-1")
        self.assertNotIn(b"long-enough-secret-1", ident.secret)
        self.assertEqual(len(ident.fingerprint.rsplit(":", 1)[1]), 32)
        registry.revoke("r1", "o1")
        ident.revoked = False
        ident.owner_id = "attacker"
        self.assertFalse(registry.is_active("r1"))
        self.assertEqual(registry.get("r1").owner_id, "o1")

    def test_direct_identity_construction_cannot_bypass_secret_floor(self):
        with self.assertRaises(ValueError):
            RobotIdentity(robot_id="r1", owner_id="o1", secret=b"short")

    def test_external_policy_mutation_does_not_widen_validator(self):
        registry, robot, _ = world()
        policy = SpendingPolicy("owner-01", 30, 80)
        policies = {"robot-01": policy}
        v = Validator(registry, policies)
        policy.per_task_limit = 9999
        policies["robot-01"] = SpendingPolicy("owner-01", 9999, 9999)
        self.assertEqual(v.policies["robot-01"].per_task_limit, 30)
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3))
        self.assertTrue(v.validate(ep).accepted)

    def test_shared_policy_object_is_not_double_charged(self):
        registry = IdentityRegistry()
        registry.register("robot-01", "owner-01", secret=SECRET1)
        shared = SpendingPolicy("owner-01", 30, 80)
        robot = WarehouseRobot("robot-01", registry, shared)
        v = Validator(registry, {"robot-01": shared})
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3))  # spend 8
        self.assertTrue(v.validate(ep).accepted)
        self.assertEqual(v.policies["robot-01"].spent_on(1), 8)

    def test_chain_state_isolated_from_returned_objects(self):
        registry, robot, _ = world(checkpoint_every=1)
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3))
        head = robot.chain.head_hash
        ep.outcome = {"status": "delivered", "item": "gold", "drop": [5, 3]}
        robot.chain.episodes[0].outcome = {"status": "delivered",
                                           "item": "gold", "drop": [5, 3]}
        robot.chain.checkpoints[0].spent_today = 0
        self.assertEqual(robot.chain.head_hash, head)
        self.assertTrue(robot.chain.verify_local(registry))
        forged = tampered(ep, instruction=dict(ep.instruction, item="gold"))
        forged.instruction["item"] = "platinum"
        self.assertEqual(ep.instruction["item"], "box")

    def test_verify_local_recomputes_checkpoint_spend(self):
        _, robot, _ = world(checkpoint_every=1)
        robot.run_task("task-1", "box", (2, 3), (5, 3))
        robot.chain._checkpoints[0].spent_today = 0
        robot.chain._checkpoints[0].spent_by_category = {}
        robot.chain.registry = None  # even without signature checks
        self.assertFalse(robot.chain.verify_local())


class SimulationFailureTests(unittest.TestCase):
    def test_duplicate_task_mutates_no_state(self):
        _, robot, _ = world()
        robot.run_task("task-1", "box", (2, 3), (5, 3))
        before = (robot.policy.spent_on(1), robot.battery, robot.position)
        with self.assertRaises(ValueError):
            robot.run_task("task-1", "box", (2, 3), (5, 3))
        self.assertEqual((robot.policy.spent_on(1), robot.battery,
                          robot.position), before)

    def test_revoked_robot_mutates_no_state(self):
        registry, robot, _ = world()
        registry.revoke("robot-01", "owner-01")
        with self.assertRaises(ValueError):
            robot.run_task("task-1", "box", (2, 3), (5, 3))
        self.assertEqual(robot.policy.spent_on(1), 0)
        self.assertEqual(robot.battery, 100)
        self.assertEqual(robot.position, (0, 0))

    def test_bad_simulation_inputs_rejected_before_signing(self):
        _, robot, _ = world()
        for call in (
                lambda: robot.run_task("t", "box", (1, 1), (2, 1),
                                       spend_units=float("nan")),
                lambda: robot.run_task("t", "box", (1, 1), (2, 1), day=True),
                lambda: robot.run_task("t", "x" * 1000, (1, 1), (2, 1)),
                lambda: robot.run_task("t", "box", (10 ** 9, 1), (2, 1)),
                lambda: robot.run_task("bad task", "box", (1, 1), (2, 1)),
        ):
            with self.assertRaises(ValueError):
                call()
        self.assertEqual(robot.policy.spent_on(1), 0)
        self.assertEqual(len(robot.chain.episodes), 0)


class CheckpointSeedTests(unittest.TestCase):
    def _signed_cp(self, registry, **kw):
        cp = Checkpoint(robot_id="robot-01", key_version=1, **kw)
        cp.signature = registry.sign_payload("robot-01", cp.signing_payload())
        return cp

    def test_fork_checkpoint_cannot_reseed_advanced_validator(self):
        registry, robot, v = world()
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3))
        self.assertTrue(v.validate(ep).accepted)
        fork = self._signed_cp(registry, upto_seq=99, head_hash="a" * 64,
                               day=1, spent_today=0, spent_by_category={})
        with self.assertRaises(ValueError):
            v.seed_from_checkpoint(fork)
        self.assertEqual(v.seq_for("robot-01"), 1)
        self.assertEqual(v.policies["robot-01"].spent_on(1), 8)

    def test_future_checkpoint_rejected_by_validator_clock(self):
        registry, _, v = world(current_day=1)
        future = self._signed_cp(registry, upto_seq=5, head_hash="a" * 64,
                                 day=99, spent_today=0, spent_by_category={})
        with self.assertRaises(ValueError):
            v.seed_from_checkpoint(future)

    def test_seeded_checkpoint_cannot_lower_spend(self):
        registry, robot, _ = world(checkpoint_every=2, cats=dict(CATS))
        robot.run_task("task-1", "box", (2, 3), (5, 3))
        robot.run_task("task-2", "box", (5, 6), (1, 6))
        cp = robot.chain.checkpoints[0]  # spent 15 delivery day 1
        v = Validator(registry, {"robot-01": SpendingPolicy(
            "owner-01", 30, 80, category_daily_limits=dict(CATS))})
        v.seed_from_checkpoint(cp)
        cheaper = self._signed_cp(
            registry, upto_seq=3, head_hash="a" * 64,
            prev_checkpoint_hash=checkpoint_hash(cp),
            day=1, spent_today=1, spent_by_category={"delivery": 1})
        with self.assertRaises(ValueError):
            v.seed_from_checkpoint(cheaper)
        self.assertEqual(v.policies["robot-01"].spent_on(1), 15)
        self.assertEqual(v.seq_for("robot-01"), 2)


class ProofShapeTests(unittest.TestCase):
    def _bundle(self):
        registry, robot, _ = world(checkpoint_every=1, cats=dict(CATS))
        robot.run_task("task-1", "box", (2, 3), (5, 3))
        policy = SpendingPolicy("owner-01", 30, 80, category_daily_limits=dict(CATS))
        return registry, export_proof(robot.chain, registry, policy=policy), policy

    def test_malformed_bundles_fail_without_crashing(self):
        registry, bundle, policy = self._bundle()
        trusted = registry.export_identity("robot-01")
        keys = registry.export_verification_keys("robot-01")
        variants = []
        b = copy.deepcopy(bundle); b["version"] = True; variants.append(b)
        b = copy.deepcopy(bundle); b["episode_count"] = True; variants.append(b)
        b = copy.deepcopy(bundle); b["identity"] = "x"; variants.append(b)
        b = copy.deepcopy(bundle); b["identity"]["fingerprints"] = {}; variants.append(b)
        b = copy.deepcopy(bundle); b["extra"] = 1; variants.append(b)
        b = copy.deepcopy(bundle); b["checkpoints"] = b["checkpoints"] * 5; variants.append(b)
        b = copy.deepcopy(bundle); b["policy"]["owner_id"] = "attacker"; variants.append(b)
        for variant in variants:
            self.assertFalse(verify_proof(variant, trusted, keys, policy=policy).valid)
        self.assertFalse(verify_proof(bundle, dict(trusted, fingerprints=[]),
                                      keys).valid)
        self.assertFalse(verify_proof(bundle, trusted, [SECRET1]).valid)
        self.assertFalse(verify_proof(bundle, trusted, {True: SECRET1}).valid)
        self.assertTrue(verify_proof(bundle, trusted, keys, policy=policy).valid)

    def test_empty_proof_rejected_and_not_exported(self):
        registry, bundle, _ = self._bundle()
        empty = dict(bundle, episodes=[], checkpoints=[], episode_count=0,
                     head_hash="0" * 64, anchor_checkpoint=None)
        self.assertFalse(verify_proof(
            empty, registry.export_identity("robot-01"),
            registry.export_verification_keys("robot-01")).valid)
        with self.assertRaises(ValueError):
            export_proof(MemoryChain("robot-01", registry=registry), registry)

    def test_export_refuses_policy_of_another_owner(self):
        registry, robot, _ = world()
        robot.run_task("task-1", "box", (2, 3), (5, 3))
        with self.assertRaises(ValueError):
            export_proof(robot.chain, registry,
                         policy=SpendingPolicy("attacker", 999, 999))

    def test_proof_file_rejects_nan_duplicates_and_deep_nesting(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "proof.json"
            for text in ('{"version": NaN}', '{"a": 1, "a": 2}',
                         "[" * 100000 + "]" * 100000):
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError, msg=text[:20]):
                    load_proof_file(path)


if __name__ == "__main__":
    unittest.main()
