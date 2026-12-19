"""Attack + hardening tests: every audit finding gets a proof, and the
grant-value features (proof export, checkpoints, category limits) are
exercised end to end, including their failure modes."""
import copy
import math
import unittest

from robopassport import (IdentityRegistry, SpendingPolicy, Validator,
                          WarehouseRobot, export_proof, verify_proof)
from robopassport.identity import sign
from robopassport.memory import GENESIS_HASH, episode_hash, tampered

SECRET1 = b"robot-01-secret-v1-long"
SECRET2 = b"robot-01-secret-v2-long"
CATS = {"delivery": 50, "inspection": 20}


def world(per_task=30, daily=80, robot_cats=None, validator_cats=None,
          checkpoint_every=None, current_day=None):
    registry = IdentityRegistry()
    registry.register("robot-01", "owner-01", secret=SECRET1)
    robot = WarehouseRobot(
        "robot-01", registry,
        SpendingPolicy("owner-01", per_task, daily, category_daily_limits=robot_cats),
        checkpoint_every=checkpoint_every)
    validator = Validator(
        registry,
        {"robot-01": SpendingPolicy("owner-01", per_task, daily,
                                    category_daily_limits=validator_cats)},
        current_day=current_day)
    return registry, robot, validator


def resign(registry, episode, robot_id="robot-01"):
    episode.signature = registry.sign_payload(robot_id, episode.signing_payload())
    return episode


def three_tasks(robot):
    return [
        robot.run_task("task-1", "box-A", shelf=(2, 3), drop=(5, 3)),   # spend 8
        robot.run_task("task-2", "box-B", shelf=(5, 6), drop=(1, 6)),   # spend 7
        robot.run_task("task-3", "box-C", shelf=(1, 1), drop=(4, 1)),   # spend 8
    ]


class IdentityHardeningTests(unittest.TestCase):
    def test_empty_or_short_secret_rejected(self):
        r = IdentityRegistry()
        with self.assertRaises(ValueError):
            r.register("r1", "o1", secret=b"")
        with self.assertRaises(ValueError):
            r.register("r1", "o1", secret=b"short")
        r.register("r1", "o1", secret=b"long-enough-secret-1")
        with self.assertRaises(ValueError):
            r.rotate_key("r1", "o1", new_secret=b"")

    def test_revoked_id_is_tombstone_never_reregistered(self):
        r = IdentityRegistry()
        r.register("r1", "o1", secret=b"long-enough-secret-1")
        r.revoke("r1", "o1")
        with self.assertRaises(ValueError):
            r.register("r1", "o1", secret=b"another-long-secret-2")
        with self.assertRaises(ValueError):
            r.register("r1", "someone-else", secret=b"another-long-secret-2")
        with self.assertRaises(ValueError):
            r.rotate_key("r1", "o1")

    def test_rotate_cannot_reuse_any_old_secret(self):
        r = IdentityRegistry()
        r.register("r1", "o1", secret=b"first-long-secret-01")
        r.rotate_key("r1", "o1", new_secret=b"second-long-secret-2")
        with self.assertRaises(ValueError):
            r.rotate_key("r1", "o1", new_secret=b"first-long-secret-01")

    def test_historical_vs_live_verify_after_rotation(self):
        r = IdentityRegistry()
        r.register("r1", "o1", secret=b"first-long-secret-01")
        old_sig = r.sign_payload("r1", b"payload")
        r.rotate_key("r1", "o1", new_secret=b"second-long-secret-2")
        self.assertFalse(r.verify("r1", b"payload", old_sig, key_version=1))
        self.assertTrue(r.verify_historical("r1", b"payload", old_sig, key_version=1))
        exported = r.export_identity("r1")
        self.assertEqual(set(exported["fingerprints"]), {"1", "2"})
        self.assertNotIn("first-long-secret-01", str(exported))
        self.assertNotIn("second-long-secret-2", str(exported))


class PolicyHardeningTests(unittest.TestCase):
    def test_non_integer_and_nan_spend_rejected(self):
        p = SpendingPolicy("o", 10, 25)
        for bad in (float("nan"), float("inf"), 1.5, True, "5", None):
            self.assertFalse(p.check(bad, 1)[0], bad)
            self.assertFalse(p.charge(bad, 1)[0], bad)
        self.assertEqual(p.spent_on(1), 0)

    def test_zero_and_huge_spend_rejected(self):
        p = SpendingPolicy("o", 10, 25)
        self.assertFalse(p.check(0, 1)[0])
        self.assertFalse(p.check(10**30, 1)[0])

    def test_bad_day_rejected_no_fresh_buckets(self):
        p = SpendingPolicy("o", 10, 25)
        for bad_day in (-1, -100, 1.5, True, "1", float("nan")):
            self.assertFalse(p.charge(10, bad_day)[0], bad_day)
        self.assertTrue(p.charge(10, 1)[0])

    def test_category_daily_limits_are_separate_buckets(self):
        p = SpendingPolicy("o", 50, 80, category_daily_limits=dict(CATS))
        self.assertTrue(p.charge(50, 1, "delivery")[0])
        self.assertFalse(p.charge(1, 1, "delivery")[0])      # delivery cap hit
        self.assertTrue(p.charge(20, 1, "inspection")[0])    # inspection unaffected
        self.assertFalse(p.charge(1, 1, "inspection")[0])
        self.assertTrue(p.charge(10, 2, "delivery")[0])      # next day resets

    def test_unknown_or_unallowed_category_denied(self):
        p = SpendingPolicy("o", 30, 80, category_daily_limits={"delivery": 50})
        self.assertFalse(p.check(1, 1, "inspection")[0])     # no allowance configured
        self.assertFalse(p.check(1, 1, "teleport")[0])       # invented category
        with self.assertRaises(ValueError):
            SpendingPolicy("o", 30, 80, category_daily_limits={"teleport": 5})
        with self.assertRaises(ValueError):
            SpendingPolicy("o", 30, 80, category_daily_limits={"delivery": 81})

    def test_kill_switch_blocks_all_categories_without_charging(self):
        p = SpendingPolicy("o", 30, 80, category_daily_limits=dict(CATS))
        p.set_kill_switch("o", True)
        self.assertFalse(p.charge(1, 1, "delivery")[0])
        self.assertFalse(p.charge(1, 1, "inspection")[0])
        self.assertEqual(p.spent_on(1), 0)


class ValidatorAttackTests(unittest.TestCase):
    def test_cross_robot_replay_rejected(self):
        registry, robot, v = world()
        registry.register("robot-02", "owner-01", secret=b"robot-02-secret-long")
        v.policies["robot-02"] = SpendingPolicy("owner-01", 30, 80)
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3))
        stolen = tampered(ep, robot_id="robot-02", seq=1, prev_hash=GENESIS_HASH)
        result = v.validate(stolen)
        self.assertFalse(result.accepted)
        self.assertFalse(result.checks["identity_signature"])

    def test_same_nonce_and_id_on_other_robot_is_not_replay(self):
        # Replay state is scoped per robot: robot-02 honestly reusing the
        # same nonce/id strings as robot-01 must not be blocked.
        registry, robot, v = world()
        registry.register("robot-02", "owner-01", secret=b"robot-02-secret-long")
        v.policies["robot-02"] = SpendingPolicy("owner-01", 30, 80)
        ep1 = robot.run_task("task-1", "box", (2, 3), (5, 3))
        self.assertTrue(v.validate(ep1).accepted)
        robot2 = WarehouseRobot("robot-02", registry, SpendingPolicy("owner-01", 30, 80))
        ep2 = robot2.run_task("task-2", "box", (2, 3), (5, 3))
        ep2 = resign(registry, tampered(ep2, episode_id=ep1.episode_id,
                                        nonce=ep1.nonce), "robot-02")
        self.assertTrue(v.validate(ep2).accepted)

    def test_sequence_gap_and_fake_genesis_rejected(self):
        registry, robot, v = world()
        eps = three_tasks(robot)
        gap = v.validate(eps[1])  # seq 2 before seq 1
        self.assertFalse(gap.accepted)
        self.assertFalse(gap.checks["chain_continuity"])
        self.assertTrue(v.validate(eps[0]).accepted)
        fake_genesis = resign(registry, tampered(
            eps[0], episode_id="robot-01-ep777", nonce="nonce-fake-genesis",
            task_id="task-777", seq=1, prev_hash=GENESIS_HASH))
        result = v.validate(fake_genesis)
        self.assertFalse(result.accepted)
        self.assertIn("fake genesis", "; ".join(result.reasons))

    def test_duplicate_task_claim_rejected(self):
        registry, robot, v = world()
        eps = three_tasks(robot)
        self.assertTrue(v.validate(eps[0]).accepted)
        reclaim = resign(registry, tampered(eps[1], task_id="task-1"))
        result = v.validate(reclaim)
        self.assertFalse(result.accepted)
        self.assertFalse(result.checks["anti_replay"])

    def test_nonce_collision_same_robot_rejected(self):
        registry, robot, v = world()
        eps = three_tasks(robot)
        self.assertTrue(v.validate(eps[0]).accepted)
        collide = resign(registry, tampered(eps[1], nonce=eps[0].nonce))
        result = v.validate(collide)
        self.assertFalse(result.accepted)
        self.assertFalse(result.checks["anti_replay"])

    def test_rotation_mid_chain_new_key_accepted_stale_key_rejected(self):
        registry, robot, v = world()
        eps = three_tasks(robot)
        self.assertTrue(v.validate(eps[0]).accepted)
        self.assertTrue(v.validate(eps[1]).accepted)
        registry.rotate_key("robot-01", "owner-01", new_secret=SECRET2)
        # Honest work after rotation is signed with v2 and accepted. Note
        # eps[2] was signed pre-rotation, so the robot re-emits task-3 work
        # as a fresh episode under the new key instead of submitting eps[2].
        fresh = robot.run_task("task-3b", "box-C", shelf=(4, 6), drop=(4, 1))
        # fresh chains onto eps[2] locally; re-anchor onto validator head
        # (eps[1]) the way a resyncing miner would after rotation.
        fresh = resign(registry, tampered(fresh, seq=3, prev_hash=episode_hash(eps[1])))
        self.assertEqual(fresh.key_version, 2)
        self.assertTrue(v.validate(fresh).accepted)
        # Attacker with the compromised old key tries to extend the chain.
        stale = tampered(fresh, episode_id="robot-01-ep888", nonce="nonce-stale-key",
                         task_id="task-888", seq=4, prev_hash=episode_hash(fresh),
                         key_version=1)
        stale.signature = sign(SECRET1, stale.signing_payload())
        result = v.validate(stale)
        self.assertFalse(result.accepted)
        self.assertIn("stale key version", "; ".join(result.reasons))
        # Pre-rotation history still verifies historically.
        self.assertTrue(registry.verify_historical(
            "robot-01", eps[0].signing_payload(), eps[0].signature, 1))

    def test_day_backwards_and_validator_clock_pin(self):
        registry, robot, v = world()
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3), day=2)
        self.assertTrue(v.validate(ep).accepted)
        backdated = resign(registry, tampered(
            ep, episode_id="robot-01-ep901", nonce="nonce-backdated",
            task_id="task-901", seq=2, prev_hash=episode_hash(ep), day=1))
        result = v.validate(backdated)
        self.assertFalse(result.accepted)
        self.assertFalse(result.checks["policy_compliance"])

        registry2, robot2, v2 = world(current_day=1)
        future = robot2.run_task("task-1", "box", (2, 3), (5, 3), day=2)
        result2 = v2.validate(future)  # claimed day != validator day
        self.assertFalse(result2.accepted)
        v2.advance_day(2)
        self.assertTrue(v2.validate(future).accepted)
        with self.assertRaises(ValueError):
            v2.advance_day(1)

    def test_tampered_spend_or_category_after_signing_rejected(self):
        _, robot, v = world()
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3))
        self.assertFalse(v.validate(tampered(ep, spend_units=1)).accepted)
        self.assertFalse(v.validate(tampered(ep, category="inspection")).accepted)
        self.assertTrue(v.validate(ep).accepted)

    def test_signed_category_mismatch_rejected(self):
        registry, robot, v = world()
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3))
        relabelled = resign(registry, tampered(ep, category="inspection"))
        result = v.validate(relabelled)
        self.assertFalse(result.accepted)
        self.assertFalse(result.checks["outcome_consistency"])

    def test_category_cap_enforced_by_validator(self):
        _, robot, v = world(validator_cats={"delivery": 10, "inspection": 20})
        eps = three_tasks(robot)
        self.assertTrue(v.validate(eps[0]).accepted)       # delivery 8/10
        result = v.validate(eps[1])                        # +7 would exceed 10
        self.assertFalse(result.accepted)
        self.assertIn("delivery daily limit", "; ".join(result.reasons))

    def test_inspection_episode_accepted_and_zone_checked(self):
        registry, robot, v = world(robot_cats=dict(CATS), validator_cats=dict(CATS))
        ep = robot.run_inspection("insp-1", zone=(3, 4))
        self.assertEqual(ep.category, "inspection")
        forged = resign(registry, tampered(
            ep, outcome={"status": "inspected", "zone": [9, 9]}))
        self.assertFalse(v.validate(forged).accepted)
        self.assertTrue(v.validate(ep).accepted)

    def test_underreported_distance_rejected(self):
        registry, robot, v = world()
        ep = robot.run_task("task-1", "box", (0, 5), (5, 5))  # true distance 10
        shrunk = resign(registry, tampered(
            ep, spend_units=1,
            sensor_summary=dict(ep.sensor_summary, distance_cells=1)))
        result = v.validate(shrunk)
        self.assertFalse(result.accepted)
        self.assertFalse(result.checks["outcome_consistency"])

    def test_malformed_episodes_rejected_without_crashing(self):
        _, robot, v = world()
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3))
        bad_variants = [
            tampered(ep, instruction="oops"),
            tampered(ep, spend_units=float("nan")),
            tampered(ep, spend_units="5"),
            tampered(ep, spend_units=10**40),
            tampered(ep, spend_units=True),
            tampered(ep, day=-3),
            tampered(ep, seq=0),
            tampered(ep, signature=""),
            tampered(ep, nonce="short"),
            tampered(ep, sensor_summary={"distance_cells": math.nan}),
        ]
        for bad in bad_variants:
            result = v.validate(bad)
            self.assertFalse(result.accepted, bad)
            self.assertEqual(result.score, 0, bad)
        self.assertEqual(v.head_for("robot-01"), GENESIS_HASH)
        self.assertTrue(v.validate(ep).accepted)  # honest work unaffected

    def test_zero_spend_zero_distance_not_accepted(self):
        registry, robot, v = world()
        ep = robot.run_task("task-0", "box", (0, 0), (0, 0))
        self.assertEqual(ep.outcome["status"], "denied")
        crafted = resign(registry, tampered(
            ep, outcome={"status": "delivered", "item": "box", "drop": [0, 0]}))
        self.assertFalse(v.validate(crafted).accepted)

    def test_kill_switch_on_validator_mirror_rejected(self):
        _, robot, v = world()
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3))
        v.policies["robot-01"].set_kill_switch("owner-01", True)
        result = v.validate(ep)
        self.assertFalse(result.accepted)
        self.assertIn("kill switch", "; ".join(result.reasons))

    def test_policy_owner_mismatch_rejected(self):
        registry, robot, _ = world()
        ep = robot.run_task("task-1", "box", (2, 3), (5, 3))
        v = Validator(registry, {"robot-01": SpendingPolicy("attacker", 30, 80)})
        self.assertFalse(v.validate(ep).accepted)

    def test_tampered_head_episode_detected_by_verify_local(self):
        registry, robot, _ = world()
        ep = robot.run_task("task-1", "box", (1, 1), (2, 1))
        self.assertTrue(robot.chain.verify_local(registry))
        # Mutating the returned episode no longer reaches stored state
        # (chain stores/returns deep copies)...
        ep.outcome = {"status": "delivered", "item": "gold", "drop": [2, 1]}
        self.assertTrue(robot.chain.verify_local(registry))
        # ...but tampering with the stored episode itself (white-box)
        # is still caught by signature verification.
        robot.chain._episodes[0].outcome = {
            "status": "delivered", "item": "gold", "drop": [2, 1]}
        self.assertFalse(robot.chain.verify_local(registry))


class CheckpointTests(unittest.TestCase):
    def test_auto_checkpoint_and_fresh_validator_resumes(self):
        registry, robot, v = world(checkpoint_every=2)
        eps = three_tasks(robot)
        self.assertEqual(len(robot.chain.checkpoints), 1)
        cp = robot.chain.checkpoints[0]
        self.assertEqual((cp.upto_seq, cp.spent_today), (2, 15))
        self.assertEqual(cp.spent_by_category, {"delivery": 15})
        fresh = Validator(registry, {"robot-01": SpendingPolicy("owner-01", 30, 80)})
        fresh.seed_from_checkpoint(cp)
        self.assertEqual(fresh.seq_for("robot-01"), 2)
        self.assertTrue(fresh.validate(eps[2]).accepted)
        self.assertFalse(fresh.validate(eps[1]).accepted)  # old episode replay

    def test_checkpoint_seed_restores_category_budget(self):
        registry, robot, _ = world(checkpoint_every=2)
        eps = three_tasks(robot)
        cp = robot.chain.checkpoints[0]  # delivery spent 15 on day 1
        fresh = Validator(registry, {"robot-01": SpendingPolicy(
            "owner-01", 30, 80, category_daily_limits={"delivery": 20, "inspection": 20})})
        fresh.seed_from_checkpoint(cp)
        result = fresh.validate(eps[2])  # +8 delivery would exceed cap 20
        self.assertFalse(result.accepted)
        self.assertIn("delivery daily limit", "; ".join(result.reasons))

    def test_checkpoint_rollback_and_forgery_rejected(self):
        registry, robot, v = world(checkpoint_every=1)
        three_tasks(robot)
        cp1, cp2 = robot.chain.checkpoints[0], robot.chain.checkpoints[1]
        v.seed_from_checkpoint(cp2)
        with self.assertRaises(ValueError):
            v.seed_from_checkpoint(cp1)  # rollback
        forged = copy.deepcopy(cp2)
        forged.head_hash = "f" * 64
        fresh = Validator(registry, {"robot-01": SpendingPolicy("owner-01", 30, 80)})
        with self.assertRaises(ValueError):
            fresh.seed_from_checkpoint(forged)

    def test_stale_key_checkpoint_needs_explicit_trust(self):
        registry, robot, _ = world(checkpoint_every=2)
        three_tasks(robot)
        cp = robot.chain.checkpoints[0]
        registry.rotate_key("robot-01", "owner-01", new_secret=SECRET2)
        fresh = Validator(registry, {"robot-01": SpendingPolicy("owner-01", 30, 80)})
        with self.assertRaises(ValueError):
            fresh.seed_from_checkpoint(cp)
        fresh.seed_from_checkpoint(cp, allow_historical=True)
        self.assertEqual(fresh.seq_for("robot-01"), 2)


class ProofTests(unittest.TestCase):
    def _bundle(self, **kw):
        registry, robot, v = world(checkpoint_every=2, **kw)
        eps = three_tasks(robot)
        for ep in eps:
            assert v.validate(ep).accepted
        policy = SpendingPolicy("owner-01", 30, 80, category_daily_limits=dict(CATS))
        bundle = export_proof(robot.chain, registry, policy=policy)
        return registry, robot, bundle, policy

    def test_full_proof_verifies_offline(self):
        registry, _, bundle, policy = self._bundle()
        self.assertNotIn(SECRET1.decode(), str(bundle))
        result = verify_proof(bundle, registry.export_identity("robot-01"),
                              registry.export_verification_keys("robot-01"),
                              policy=policy)
        self.assertTrue(result.valid, result.reasons)
        self.assertEqual(result.episodes_checked, 3)
        self.assertEqual(result.checkpoints_checked, 1)
        self.assertTrue(result.policy_checked)
        self.assertEqual(result.total_spend_by_category, {"delivery": 23})

    def test_tampered_bundle_rejected(self):
        registry, _, bundle, policy = self._bundle()
        trusted = registry.export_identity("robot-01")
        keys = registry.export_verification_keys("robot-01")
        for mutate in (
            lambda b: b["episodes"][0].update(spend_units=1),
            lambda b: b["episodes"][1].update(category="inspection"),
            lambda b: b.update(head_hash="f" * 64),
            lambda b: b["episodes"].pop(1),  # gap
            lambda b: b["checkpoints"][0].update(spent_today=0,
                                                 spent_by_category={}),
        ):
            forged = copy.deepcopy(bundle)
            mutate(forged)
            self.assertFalse(verify_proof(forged, trusted, keys, policy=policy).valid)

    def test_fabricated_identity_bundle_rejected(self):
        # Attacker builds a fully self-consistent chain under the same
        # robot_id but their own key; pinned trusted identity exposes it.
        registry, _, bundle, policy = self._bundle()
        attacker = IdentityRegistry()
        attacker.register("robot-01", "owner-01", secret=b"attacker-secret-long-1")
        fake_robot = WarehouseRobot("robot-01", attacker,
                                    SpendingPolicy("owner-01", 30, 80))
        three_tasks(fake_robot)
        fake_bundle = export_proof(fake_robot.chain, attacker)
        result = verify_proof(fake_bundle, registry.export_identity("robot-01"),
                              registry.export_verification_keys("robot-01"),
                              policy=policy)
        self.assertFalse(result.valid)
        # Wrong verification key material is also bound out by fingerprint.
        result2 = verify_proof(bundle, registry.export_identity("robot-01"),
                               {1: b"attacker-secret-long-1"}, policy=policy)
        self.assertFalse(result2.valid)

    def test_partial_proof_from_checkpoint(self):
        registry, robot, bundle, policy = self._bundle()
        cp = robot.chain.checkpoints[0]
        partial = export_proof(robot.chain, registry, policy=policy, from_checkpoint=cp)
        self.assertEqual(partial["episode_count"], 1)
        result = verify_proof(partial, registry.export_identity("robot-01"),
                              registry.export_verification_keys("robot-01"),
                              policy=policy)
        self.assertTrue(result.valid, result.reasons)
        self.assertEqual(result.anchored_from_seq, 2)
        forged = copy.deepcopy(partial)
        forged["anchor_checkpoint"]["spent_today"] = 0
        forged["anchor_checkpoint"]["spent_by_category"] = {}
        self.assertFalse(verify_proof(
            forged, registry.export_identity("robot-01"),
            registry.export_verification_keys("robot-01"), policy=policy).valid)

    def test_proof_across_key_rotation(self):
        registry, robot, v = world(checkpoint_every=2)
        eps = three_tasks(robot)
        for ep in eps:
            assert v.validate(ep).accepted
        registry.rotate_key("robot-01", "owner-01", new_secret=SECRET2)
        ep4 = robot.run_task("task-4", "box-D", shelf=(4, 4), drop=(6, 4))
        self.assertTrue(v.validate(ep4).accepted)
        bundle = export_proof(robot.chain, registry)
        trusted = registry.export_identity("robot-01")
        keys = registry.export_verification_keys("robot-01")
        self.assertTrue(verify_proof(bundle, trusted, keys).valid)
        # Without the historical v1 key the pre-rotation episodes fail.
        self.assertFalse(verify_proof(bundle, trusted, {2: keys[2]}).valid)

    def test_revoked_identity_proof_needs_historical_flag(self):
        registry, _, bundle, _ = self._bundle()
        registry.revoke("robot-01", "owner-01")
        trusted = registry.export_identity("robot-01")
        keys = registry.export_verification_keys("robot-01")
        self.assertFalse(verify_proof(bundle, trusted, keys).valid)
        self.assertTrue(verify_proof(bundle, trusted, keys,
                                     allow_revoked_historical=True).valid)

    def test_policy_recomputation_catches_over_cap_history(self):
        registry, _, bundle, _ = self._bundle()
        strict = SpendingPolicy("owner-01", 30, 80,
                                category_daily_limits={"delivery": 10,
                                                       "inspection": 20})
        result = verify_proof(bundle, registry.export_identity("robot-01"),
                              registry.export_verification_keys("robot-01"),
                              policy=strict)
        self.assertFalse(result.valid)
        self.assertIn("policy recomputation", "; ".join(result.reasons))


if __name__ == "__main__":
    unittest.main()
