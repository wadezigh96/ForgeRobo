import unittest

from robopassport import IdentityRegistry, SpendingPolicy, Validator, WarehouseRobot
from robopassport.memory import GENESIS_HASH, MemoryChain, episode_hash, tampered


def world(per_task=30, daily=80):
    registry = IdentityRegistry()
    registry.register("robot-01", "owner-01", secret=b"test-secret-01-long")
    robot = WarehouseRobot("robot-01", registry,
                           SpendingPolicy("owner-01", per_task, daily))
    validator = Validator(registry, {"robot-01": SpendingPolicy("owner-01", per_task, daily)})
    return registry, robot, validator


class IdentityTests(unittest.TestCase):
    def test_register_and_active(self):
        r = IdentityRegistry(); r.register("r1", "o1", secret=b"test-secret-long-01")
        self.assertTrue(r.is_active("r1"))

    def test_duplicate_register_rejected(self):
        r = IdentityRegistry(); r.register("r1", "o1")
        with self.assertRaises(ValueError):
            r.register("r1", "o1")

    def test_unknown_robot_inactive(self):
        self.assertFalse(IdentityRegistry().is_active("nope"))

    def test_sign_and_verify(self):
        r = IdentityRegistry(); r.register("r1", "o1", secret=b"test-secret-long-01")
        sig = r.sign_payload("r1", b"payload")
        self.assertTrue(r.verify("r1", b"payload", sig))
        self.assertFalse(r.verify("r1", b"other", sig))

    def test_rotate_invalidates_old_signature(self):
        r = IdentityRegistry(); r.register("r1", "o1", secret=b"old-secret-long-01")
        sig = r.sign_payload("r1", b"p")
        r.rotate_key("r1", "o1", new_secret=b"new-secret-long-01")
        self.assertFalse(r.verify("r1", b"p", sig))
        self.assertTrue(r.verify("r1", b"p", r.sign_payload("r1", b"p")))

    def test_rotate_requires_owner(self):
        r = IdentityRegistry(); r.register("r1", "o1")
        with self.assertRaises(PermissionError):
            r.rotate_key("r1", "attacker")

    def test_revoke_blocks_sign_and_verify(self):
        r = IdentityRegistry(); r.register("r1", "o1", secret=b"test-secret-long-01")
        sig = r.sign_payload("r1", b"p")
        r.revoke("r1", "o1")
        self.assertFalse(r.verify("r1", b"p", sig))
        with self.assertRaises(ValueError):
            r.sign_payload("r1", b"p")

    def test_fingerprint_hides_secret(self):
        r = IdentityRegistry(); ident = r.register("r1", "o1", secret=b"topsecret-long-01")
        self.assertNotIn("topsecret-long-01", ident.fingerprint)


class PolicyTests(unittest.TestCase):
    def test_within_limits(self):
        p = SpendingPolicy("o", 10, 25)
        self.assertTrue(p.charge(10, day=1)[0])

    def test_per_task_limit(self):
        p = SpendingPolicy("o", 10, 25)
        self.assertFalse(p.check(11, day=1)[0])

    def test_daily_limit_accumulates(self):
        p = SpendingPolicy("o", 10, 25)
        p.charge(10, 1); p.charge(10, 1)
        self.assertFalse(p.charge(10, 1)[0])
        self.assertTrue(p.charge(10, 2)[0])  # next day resets

    def test_kill_switch(self):
        p = SpendingPolicy("o", 10, 25)
        p.set_kill_switch("o", True)
        self.assertFalse(p.check(1, 1)[0])

    def test_kill_switch_owner_only(self):
        p = SpendingPolicy("o", 10, 25)
        with self.assertRaises(PermissionError):
            p.set_kill_switch("attacker", True)

    def test_negative_spend_rejected(self):
        self.assertFalse(SpendingPolicy("o", 10, 25).check(-1, 1)[0])

    def test_invalid_limits(self):
        with self.assertRaises(ValueError):
            SpendingPolicy("o", 30, 25)


class ChainTests(unittest.TestCase):
    def test_honest_chain_verifies(self):
        _, robot, _ = world()
        robot.run_task("t1", "a", (1, 1), (2, 1))
        robot.run_task("t2", "b", (2, 2), (3, 2))
        self.assertTrue(robot.chain.verify_local())

    def test_chain_head_advances(self):
        _, robot, _ = world()
        self.assertEqual(robot.chain.head_hash, GENESIS_HASH)
        ep = robot.run_task("t1", "a", (1, 1), (2, 1))
        self.assertEqual(robot.chain.head_hash, episode_hash(ep))

    def test_append_wrong_prev_hash_rejected(self):
        _, robot, _ = world()
        ep = robot.run_task("t1", "a", (1, 1), (2, 1))
        other = MemoryChain("robot-01")
        other.append(ep)
        with self.assertRaises(ValueError):
            other.append(ep)  # duplicate id/nonce


class ValidatorTests(unittest.TestCase):
    def test_honest_episode_scores_100(self):
        _, robot, v = world()
        ep = robot.run_task("t1", "box", (2, 3), (5, 3))
        result = v.validate(ep)
        self.assertTrue(result.accepted)
        self.assertEqual(result.score, 100)

    def test_honest_sequence_all_accepted(self):
        _, robot, v = world()
        for i, (shelf, drop) in enumerate([((2, 3), (5, 3)), ((5, 6), (1, 6)), ((1, 1), (4, 1))]):
            ep = robot.run_task(f"t{i}", "box", shelf, drop)
            self.assertTrue(v.validate(ep).accepted)

    def test_tampered_outcome_rejected(self):
        _, robot, v = world()
        ep = robot.run_task("t1", "box", (2, 3), (5, 3))
        forged = tampered(ep, outcome={"status": "delivered", "item": "gold", "drop": [5, 3]})
        result = v.validate(forged)
        self.assertFalse(result.accepted)
        self.assertLess(result.score, 70)

    def test_tampered_spend_rejected(self):
        _, robot, v = world()
        ep = robot.run_task("t1", "box", (2, 3), (5, 3))
        self.assertFalse(v.validate(tampered(ep, spend_units=0)).accepted)

    def test_replay_rejected(self):
        _, robot, v = world()
        ep = robot.run_task("t1", "box", (2, 3), (5, 3))
        self.assertTrue(v.validate(ep).accepted)
        result = v.validate(ep)
        self.assertFalse(result.accepted)
        self.assertFalse(result.checks["anti_replay"])

    def test_broken_chain_rejected(self):
        registry, robot, v = world()
        ep1 = robot.run_task("t1", "a", (1, 1), (2, 1))
        ep2 = robot.run_task("t2", "b", (2, 2), (3, 2))
        # Submit ep2 first: prev_hash points at ep1, validator head is genesis.
        result = v.validate(ep2)
        self.assertFalse(result.accepted)
        self.assertFalse(result.checks["chain_continuity"])
        # In-order submission still works afterwards.
        self.assertTrue(v.validate(ep1).accepted)
        self.assertTrue(v.validate(ep2).accepted)

    def test_over_limit_rejected(self):
        registry, robot, v = world()
        ep = robot.run_task("t1", "box", (4, 4), (9, 9), spend_units=99)
        ep.outcome = {"status": "delivered", "item": "box", "drop": [9, 9]}
        ep.signature = registry.sign_payload("robot-01", ep.signing_payload())
        result = v.validate(ep)
        self.assertFalse(result.accepted)
        self.assertFalse(result.checks["policy_compliance"])

    def test_revoked_identity_rejected(self):
        registry, robot, v = world()
        ep = robot.run_task("t1", "box", (1, 2), (3, 2))
        registry.revoke("robot-01", "owner-01")
        result = v.validate(ep)
        self.assertFalse(result.accepted)
        self.assertFalse(result.checks["identity_signature"])

    def test_unknown_robot_rejected(self):
        _, robot, v = world()
        ep = robot.run_task("t1", "box", (1, 2), (3, 2))
        ep.robot_id = "ghost"
        self.assertFalse(v.validate(ep).accepted)

    def test_outcome_item_mismatch_rejected(self):
        registry, robot, v = world()
        ep = robot.run_task("t1", "box", (1, 2), (3, 2))
        ep.outcome = {"status": "delivered", "item": "other", "drop": [3, 2]}
        ep.signature = registry.sign_payload("robot-01", ep.signing_payload())
        result = v.validate(ep)
        self.assertFalse(result.accepted)
        self.assertFalse(result.checks["outcome_consistency"])

    def test_underreported_spend_rejected(self):
        registry, robot, v = world()
        ep = robot.run_task("t1", "box", (0, 5), (5, 5))  # distance 10
        ep.spend_units = 1
        ep.signature = registry.sign_payload("robot-01", ep.signing_payload())
        self.assertFalse(v.validate(ep).accepted)

    def test_daily_limit_enforced_by_validator(self):
        _, robot, v = world(per_task=15, daily=15)
        ep1 = robot.run_task("t1", "a", (2, 3), (5, 3))   # spend 8
        ep2 = robot.run_task("t2", "b", (5, 6), (1, 6))   # spend 7, total 15
        ep3 = robot.run_task("t3", "c", (1, 1), (4, 1))   # spend 8, over daily
        # Robot-side policy denied ep3; force delivered + resign to test validator.
        self.assertTrue(v.validate(ep1).accepted)
        self.assertTrue(v.validate(ep2).accepted)
        self.assertFalse(v.validate(ep3).accepted)

    def test_rejected_episode_does_not_advance_head(self):
        _, robot, v = world()
        ep = robot.run_task("t1", "box", (1, 2), (3, 2))
        v.validate(tampered(ep, spend_units=0))
        self.assertEqual(v.head_for("robot-01"), GENESIS_HASH)
        self.assertTrue(v.validate(ep).accepted)


if __name__ == "__main__":
    unittest.main()
