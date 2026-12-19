import copy
import math
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import patch

from ghosthands import DELIVERY_TASK, INSPECTION_TASK, GhostHands, replay, validate
from ghosthands.dataset import _split_cents
from ghosthands.environment import Task
from ghosthands.teachers import (
    beginner_demo,
    bot_demo,
    expert_demo,
    plagiarist_demo,
)
from ghosthands.validator import containment, demo_hash, normalized, similarity

D = DELIVERY_TASK
I = INSPECTION_TASK


class ValidatorQualityTests(unittest.TestCase):
    def test_expert_scores_high_and_accepted(self):
        v = validate("ana", D, expert_demo(D))
        self.assertTrue(v.accepted)
        self.assertGreaterEqual(v.score, 90)

    def test_beginner_medium_and_accepted(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        v = gh.submit("bima", D, beginner_demo(D))
        self.assertTrue(v.accepted)
        self.assertGreaterEqual(v.score, 60)
        self.assertLess(v.score, 85)

    def test_bot_rejected_with_reason(self):
        v = validate("bot", D, bot_demo(D))
        self.assertFalse(v.accepted)
        self.assertTrue(v.cheat)
        self.assertLessEqual(v.score, 10)
        self.assertTrue(any("cheat_action" in r for r in v.reasons))

    def test_plagiarist_rejected(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        v = gh.submit("cici", D, plagiarist_demo(D))
        self.assertFalse(v.accepted)
        self.assertTrue(v.cheat)
        self.assertTrue(any("plagiarism" in r for r in v.reasons))

    def test_time_shifted_copy_still_plagiarism(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        shifted = []
        for a in expert_demo(D):
            shifted += ["wait", a]
        v = gh.submit("cici", D, shifted)
        self.assertFalse(v.accepted)
        self.assertTrue(v.cheat)

    def test_padded_copy_still_plagiarism(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        padded = ["left", "right"] + expert_demo(D)
        v = gh.submit("cici", D, padded)
        self.assertFalse(v.accepted)

    def test_same_teacher_resubmit_not_plagiarism_of_self(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        v = gh.submit("ana", D, expert_demo(D))
        self.assertFalse(v.cheat)

    def test_inspection_expert_accepted(self):
        v = validate("ana", I, expert_demo(I))
        self.assertTrue(v.accepted)
        self.assertGreaterEqual(v.score, 85)

    def test_inspection_beginner_accepted_lower(self):
        gh = GhostHands()
        gh.submit("ana", I, expert_demo(I))
        v = gh.submit("bima", I, beginner_demo(I))
        self.assertTrue(v.accepted)

    def test_incomplete_task_rejected(self):
        v = validate("ana", D, expert_demo(D)[:4])
        self.assertFalse(v.accepted)
        self.assertIn("task_not_completed", v.reasons)

    def test_collisions_reduce_safety(self):
        actions = ["right", "right", "right", "down", "down", "down"]  # into obstacle zone
        v = validate("ana", D, actions)
        self.assertLess(v.components["safety"], 10)

    def test_wall_collision_counted(self):
        r = replay(D, ["left", "up"])
        self.assertEqual(r.collisions, 2)

    def test_components_sum_to_score(self):
        v = validate("ana", D, expert_demo(D))
        self.assertAlmostEqual(sum(v.components.values()), v.score, places=1)


class AttackTests(unittest.TestCase):
    def test_teleport_rejected(self):
        v = validate("x", D, ["teleport", "grab", "teleport", "drop"])
        self.assertFalse(v.accepted)
        self.assertTrue(v.cheat)

    def test_peek_state_rejected(self):
        v = validate("x", D, ["peek_state"] + expert_demo(D))
        self.assertFalse(v.accepted)
        self.assertTrue(v.cheat)

    def test_unknown_action_rejected(self):
        v = validate("x", D, ["fly"] + expert_demo(D))
        self.assertFalse(v.accepted)
        self.assertTrue(any("illegal" in r for r in v.reasons))

    def test_empty_demonstration_rejected(self):
        v = validate("x", D, [])
        self.assertFalse(v.accepted)
        self.assertIn("empty_demonstration", v.reasons)

    def test_huge_demonstration_rejected(self):
        v = validate("x", D, ["wait"] * 401)
        self.assertFalse(v.accepted)
        self.assertIn("demonstration_too_large", v.reasons)

    def test_malformed_actions_rejected(self):
        for bad in [None, "right", [1, 2], [{"a": 1}], 42]:
            v = validate("x", D, bad)
            self.assertFalse(v.accepted, bad)

    def test_invalid_teacher_rejected(self):
        for bad in ["", "   ", None, 7]:
            v = validate(bad, D, expert_demo(D))  # type: ignore[arg-type]
            self.assertFalse(v.accepted, bad)

    def test_grab_without_object_illegal(self):
        v = validate("x", D, ["grab"] + expert_demo(D))
        self.assertFalse(v.accepted)

    def test_drop_without_object_illegal(self):
        v = validate("x", D, ["drop"] + expert_demo(D))
        self.assertFalse(v.accepted)

    def test_demo_cannot_mutate_task(self):
        before = copy.deepcopy(D)
        validate("x", D, bot_demo(D))
        replay(D, expert_demo(D))
        self.assertEqual(D, before)

    def test_score_manipulation_via_extra_actions_fails(self):
        # Appending junk after success lowers efficiency, never raises score.
        clean = validate("ana", D, expert_demo(D))
        junk = validate("ana", D, expert_demo(D) + ["wait"] * 50)
        self.assertLess(junk.score, clean.score)

    def test_all_waits_scores_zero_success(self):
        v = validate("x", D, ["wait"] * 20)
        self.assertFalse(v.accepted)
        self.assertEqual(v.components["success"], 0)


class DatasetMarketTests(unittest.TestCase):
    def setUp(self):
        self.gh = GhostHands()
        self.gh.submit("ana", D, expert_demo(D))
        self.gh.submit("bima", D, beginner_demo(D))

    def test_dataset_version_increments(self):
        self.assertEqual(self.gh.version, 2)
        self.assertEqual(len(self.gh.entries), 2)

    def test_license_split_70_20_10(self):
        lic = self.gh.license_dataset("robotco", 10_000)
        self.assertEqual(sum(lic.royalties.values()), 7_000)
        self.assertEqual(lic.validator_cents, 2_000)
        self.assertEqual(lic.subnet_cents, 1_000)

    def test_royalty_proportional_to_quality(self):
        lic = self.gh.license_dataset("robotco", 10_000)
        self.assertGreater(lic.royalties["ana"], lic.royalties["bima"])

    def test_royalty_total_exact_for_odd_price(self):
        lic = self.gh.license_dataset("robotco", 9_999)
        total = sum(lic.royalties.values()) + lic.validator_cents + lic.subnet_cents
        self.assertEqual(total, 9_999)

    def test_self_licensing_forbidden(self):
        with self.assertRaises(ValueError):
            self.gh.license_dataset("ana", 10_000)

    def test_negative_price_rejected(self):
        with self.assertRaises(ValueError):
            self.gh.license_dataset("robotco", -100)

    def test_zero_price_rejected(self):
        with self.assertRaises(ValueError):
            self.gh.license_dataset("robotco", 0)

    def test_float_price_rejected(self):
        with self.assertRaises(ValueError):
            self.gh.license_dataset("robotco", 99.99)  # type: ignore[arg-type]

    def test_bool_price_rejected(self):
        with self.assertRaises(ValueError):
            self.gh.license_dataset("robotco", True)  # type: ignore[arg-type]

    def test_huge_price_rejected(self):
        with self.assertRaises(ValueError):
            self.gh.license_dataset("robotco", 10**12)

    def test_empty_dataset_cannot_be_licensed(self):
        with self.assertRaises(ValueError):
            GhostHands().license_dataset("robotco", 10_000)

    def test_invalid_buyer_rejected(self):
        for bad in ["", None, 5]:
            with self.assertRaises(ValueError):
                self.gh.license_dataset(bad, 10_000)  # type: ignore[arg-type]

    def test_earnings_accumulate(self):
        self.gh.license_dataset("robotco", 10_000)
        self.gh.license_dataset("modellab", 10_000)
        self.assertGreater(self.gh.earnings_cents["ana"], 0)
        self.assertEqual(
            sum(self.gh.earnings_cents.values()), 14_000
        )

    def test_reputation_rises_with_license(self):
        before = self.gh.reputation["ana"]
        self.gh.license_dataset("robotco", 10_000)
        self.assertGreater(self.gh.reputation["ana"], before)

    def test_cheat_collapses_reputation(self):
        self.gh.submit("bot", D, bot_demo(D))
        self.assertEqual(self.gh.reputation["bot"], 0.0)

    def test_plagiarism_collapses_reputation(self):
        self.gh.submit("cici", D, plagiarist_demo(D))
        self.assertEqual(self.gh.reputation["cici"], 0.0)

    def test_rejected_demo_not_in_dataset(self):
        self.gh.submit("bot", D, bot_demo(D))
        self.assertEqual(len(self.gh.entries), 2)


class HelperTests(unittest.TestCase):
    def test_demo_hash_stable_and_unique(self):
        a = demo_hash("t", ["right"])
        self.assertEqual(a, demo_hash("t", ["right"]))
        self.assertNotEqual(a, demo_hash("t", ["left"]))

    def test_normalized_strips_waits_and_padding(self):
        self.assertEqual(
            normalized(["wait", "left", "right", "down", "wait"]), ["down"]
        )

    def test_similarity_identical_is_one(self):
        self.assertEqual(similarity(["right", "down"], ["right", "down"]), 1.0)

    def test_split_cents_exact(self):
        out = _split_cents(101, {"a": 1.0, "b": 1.0, "c": 1.0})
        self.assertEqual(sum(out.values()), 101)

    def test_optimal_steps_positive(self):
        self.assertGreater(D.optimal_steps(), 0)
        self.assertGreater(I.optimal_steps(), 0)

    def test_expert_replay_success_both_tasks(self):
        self.assertTrue(replay(D, expert_demo(D)).success)
        self.assertTrue(replay(I, expert_demo(I)).success)


class HardeningAttackTests(unittest.TestCase):
    """Regression tests for the full attack audit (post-48-test suite)."""

    # -- replay / duplicate / volume farming -------------------------------
    def test_exact_resubmit_does_not_farm_weight_or_reputation(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        rep, weights = gh.reputation["ana"], gh.contributors()
        for _ in range(5):
            v = gh.submit("ana", D, expert_demo(D))
            self.assertFalse(v.accepted)
            self.assertIn("duplicate_demonstration", v.reasons)
        self.assertEqual(len(gh.entries), 1)
        self.assertEqual(gh.contributors(), weights)
        self.assertEqual(gh.reputation["ana"], rep)

    def test_worse_variant_same_teacher_task_rejected(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        v = gh.submit("ana", D, beginner_demo(D))
        self.assertFalse(v.accepted)
        self.assertEqual(len(gh.entries), 1)
        self.assertEqual(gh.entries[0].score, 94.5)

    def test_better_resubmit_replaces_once_with_delta_reputation(self):
        gh = GhostHands()
        gh.submit("ana", D, beginner_demo(D))  # 80.0 alone in dataset
        rep_before = gh.reputation["ana"]
        v = gh.submit("ana", D, expert_demo(D))
        self.assertTrue(v.accepted)
        self.assertEqual(len(gh.entries), 1)
        self.assertEqual(gh.entries[0].score, 94.5)
        # Only the improvement is rewarded, not a second full gain.
        self.assertAlmostEqual(
            gh.reputation["ana"] - rep_before, (94.5 - 80.0) / 5.0
        )

    def test_dataset_full_rejects_new_entry(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        gh.submit("bima", D, beginner_demo(D))
        with patch("ghosthands.dataset.MAX_ENTRIES", 2):
            v = gh.submit("cici", I, expert_demo(I))
        self.assertFalse(v.accepted)
        self.assertIn("dataset_full", v.reasons)
        self.assertEqual(len(gh.entries), 2)

    # -- task spoofing / trivial tasks --------------------------------------
    def test_spoofed_easy_task_with_real_id_rejected(self):
        trivial = Task("delivery-001", "delivery", 2, 1, (0, 0), (0, 0), (1, 0))
        gh = GhostHands()
        v = gh.submit("mallory", trivial, ["grab", "right", "drop"])
        self.assertFalse(v.accepted)
        self.assertIn("unknown_task", v.reasons)
        self.assertEqual(len(gh.entries), 0)

    def test_unregistered_valid_task_cannot_enter_dataset(self):
        custom = Task("delivery-999", "delivery", 8, 8, (0, 0), (2, 1), (6, 5),
                      obstacles=D.obstacles)
        gh = GhostHands()
        v = gh.submit("mallory", custom, expert_demo(D))
        self.assertFalse(v.accepted)
        self.assertIn("unknown_task", v.reasons)

    def test_trivial_and_hostile_tasks_rejected_by_validator(self):
        cases = [
            Task("inspection-001", "inspection", 8, 8, (0, 0), None, None,
                 checkpoints=()),  # empty: wait-only used to score 80
            Task("x", "bogus", 8, 8, (0, 0), None, None),
            Task("x", "inspection", -1, -1, (0, 0), None, None,
                 checkpoints=((0, 0),)),
            Task("x", "inspection", True, True, (0, 0), None, None,
                 checkpoints=((0, 0),)),
            Task("x", "inspection", 10**9, 10**9, (0, 0), None, None,
                 checkpoints=((1, 1),)),  # BFS DoS dimensions
            Task("x", "inspection", 8, 8, (99, 99), None, None,
                 checkpoints=((99, 99),)),
            Task("x", "inspection", 8, 8, (0, 0), None, None,
                 checkpoints=((0, 0), (0, 0))),
            Task("delivery-001", "delivery", 8, 8, (0, 0), (6, 5), (6, 5)),
            Task("delivery-001", "delivery", 3, 3, (0, 0), (1, 0), (2, 2),
                 obstacles=frozenset({(1, 2), (2, 1)})),  # unreachable
            None,
            "delivery-001",
        ]
        for task in cases:
            v = validate("mallory", task, ["wait"])  # type: ignore[arg-type]
            self.assertFalse(v.accepted, task)
            self.assertIn("invalid_task", v.reasons)

    # -- identity canonicalisation / self-dealing ---------------------------
    def test_self_licensing_identity_variants_forbidden(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        for buyer in ["ANA", " ana ", "Ana"]:
            with self.assertRaises(ValueError):
                gh.license_dataset(buyer, 10_000)

    def test_teacher_identity_canonicalised(self):
        gh = GhostHands()
        v = gh.submit(" Ana ", D, expert_demo(D))
        self.assertTrue(v.accepted)
        self.assertEqual(gh.entries[0].teacher_id, "ana")
        self.assertIn("ana", gh.reputation)

    def test_hostile_teacher_ids_rejected_without_state(self):
        gh = GhostHands()
        for bad in ["ana\u200b", "ana\nfake-log", "a" * 65, [], {}, None, True]:
            v = gh.submit(bad, D, expert_demo(D))  # type: ignore[arg-type]
            self.assertFalse(v.accepted, bad)
        self.assertEqual(len(gh.entries), 0)
        self.assertEqual(dict(gh.reputation), {})

    def test_hostile_buyer_ids_rejected(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        for bad in ["buyer\u200b", "b" * 65, [], None]:
            with self.assertRaises(ValueError):
                gh.license_dataset(bad, 10_000)  # type: ignore[arg-type]

    # -- cheat variants, ban, quarantine ------------------------------------
    def test_cheat_action_spelling_variants_collapse_reputation(self):
        for cheat in ["Teleport", " teleport ", "PEEK-STATE", "peek state"]:
            gh = GhostHands()
            v = gh.submit("mallory", D, [cheat] + expert_demo(D))
            self.assertTrue(v.cheat, cheat)
            self.assertEqual(gh.reputation["mallory"], 0.0)

    def test_canonical_actions_accepted_and_stored_canonical(self):
        gh = GhostHands()
        shouted = [a.upper() for a in expert_demo(D)]
        v = gh.submit("ana", D, shouted)
        self.assertTrue(v.accepted)
        self.assertEqual(list(gh.entries[0].actions), expert_demo(D))

    def test_cheat_quarantines_prior_entries_and_bans(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        gh.submit("bima", D, beginner_demo(D))
        gh.submit("ana", D, bot_demo(D))  # caught cheating afterwards
        self.assertEqual([e.teacher_id for e in gh.entries], ["bima"])
        lic = gh.license_dataset("robotco", 10_000)
        self.assertNotIn("ana", lic.royalties)
        self.assertEqual(gh.reputation["ana"], 0.0)
        # A later honest demo from the banned identity stays out.
        v = gh.submit("ana", I, expert_demo(I))
        self.assertFalse(v.accepted)
        self.assertIn("teacher_banned", v.reasons)
        self.assertEqual(len(gh.entries), 1)

    # -- plagiarism padding evasion ------------------------------------------
    def test_loop_padded_copy_is_plagiarism(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        padded = ["right", "down", "left", "up"] * 2 + expert_demo(D)
        # Plain similarity is only 0.80; containment catches the core.
        self.assertLess(similarity(padded, expert_demo(D)), 0.90)
        self.assertGreaterEqual(containment(padded, expert_demo(D)), 0.90)
        v = gh.submit("cici", D, padded)
        self.assertFalse(v.accepted)
        # Containment alone rejects as duplicate, not a cheat ban:
        # an honest detour can contain the optimal core too.
        self.assertFalse(v.cheat)
        self.assertIn("duplicate_demonstration", v.reasons)
        self.assertEqual(len(gh.entries), 1)
        # ...and the same teacher can still submit genuine new data.
        self.assertTrue(gh.submit("cici", D, beginner_demo(D)).accepted)

    def test_detour_padded_copy_is_plagiarism(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        detour = (
            ["down"] * 5 + ["right", "right"] + ["up"] * 4 + ["grab"]
            + ["down"] * 4 + ["right"] * 4 + ["drop"]
        )
        v = gh.submit("cici", D, detour)
        self.assertFalse(v.accepted)
        self.assertFalse(v.cheat)
        self.assertIn("duplicate_demonstration", v.reasons)

    def test_plagiarism_reason_leaks_no_exact_similarity(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        v = gh.submit("cici", D, plagiarist_demo(D))
        self.assertTrue(any("plagiarism" in r for r in v.reasons))
        self.assertFalse(any(any(ch.isdigit() for ch in r) for r in v.reasons))

    # -- licensing: dust, replay, rounding -----------------------------------
    def test_dust_license_below_minimum_rejected(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        for price in [1, 2, 99]:
            with self.assertRaises(ValueError):
                gh.license_dataset("robotco", price)

    def test_duplicate_license_replay_rejected(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        gh.license_dataset("robotco", 10_000)
        with self.assertRaises(ValueError):
            gh.license_dataset(" RobotCo ", 10_000)
        # A different buyer, and the same buyer after the dataset
        # actually changes, are legitimate new licenses.
        gh.license_dataset("modellab", 10_000)
        gh.submit("bima", D, beginner_demo(D))
        gh.license_dataset("robotco", 10_000)
        self.assertEqual(len(gh.licenses), 3)

    def test_license_reputation_scales_with_price(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        before = gh.reputation["ana"]
        gh.license_dataset("robotco", 100)  # $1 minimum license
        self.assertLess(gh.reputation["ana"] - before, 0.02)

    def test_nan_inf_and_string_prices_rejected(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        for price in [float("nan"), float("inf"), "10000", None]:
            with self.assertRaises(ValueError):
                gh.license_dataset("robotco", price)  # type: ignore[arg-type]

    def test_split_exact_and_within_one_cent_for_many_prices(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        gh.submit("bima", D, beginner_demo(D))
        for price in range(100, 2001):
            lic = gh.license_dataset(f"robotco-{price}", price)
            teacher_pool = sum(lic.royalties.values())
            self.assertEqual(
                teacher_pool + lic.validator_cents + lic.subnet_cents, price
            )
            self.assertLessEqual(abs(teacher_pool - price * 0.70), 1)
            self.assertLessEqual(abs(lic.validator_cents - price * 0.20), 1)
            self.assertLessEqual(abs(lic.subnet_cents - price * 0.10), 1)

    def test_split_cents_hostile_weights_rejected(self):
        for weights in [
            {"a": float("nan"), "b": 1},
            {"a": float("inf"), "b": 1},
            {"a": -5, "b": 10},
            {"a": True, "b": 1},
        ]:
            with self.assertRaises(ValueError):
                _split_cents(100, weights)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            _split_cents(True, {"a": 1})  # type: ignore[arg-type]

    # -- input robustness / no raw echo ---------------------------------------
    def test_malformed_existing_fails_closed_without_crash(self):
        for existing in ["abc", [("x",)], [(1, 2, 3)], [("ana", D.task_id, "right")]]:
            v = validate("cici", D, expert_demo(D), existing=existing)  # type: ignore[arg-type]
            self.assertFalse(v.accepted, existing)
            self.assertIn("malformed_existing", v.reasons)

    def test_unknown_action_not_echoed_in_reasons(self):
        payload = "fly\nFAKE-LOG-LINE" + "x" * 20
        v = validate("ana", D, [payload] + expert_demo(D))
        self.assertFalse(v.accepted)
        self.assertFalse(any("FAKE" in r or payload in r for r in v.reasons))

    def test_overlong_action_rejected_without_echo(self):
        v = validate("ana", D, ["y" * 100_000] + expert_demo(D))
        self.assertFalse(v.accepted)
        self.assertTrue(all(len(r) < 100 for r in v.reasons))

    def test_replay_rejects_malformed_actions(self):
        for bad in ["right", [1, 2], None, ["wait"] * 401]:
            with self.assertRaises(ValueError):
                replay(D, bad)  # type: ignore[arg-type]

    def test_score_always_finite(self):
        gh = GhostHands()
        for actions in [expert_demo(D), beginner_demo(D), bot_demo(D), ["wait"]]:
            v = gh.submit("ana", D, actions)
            self.assertTrue(math.isfinite(v.score))

    # -- state mutation through the public API --------------------------------
    def test_public_state_is_read_only(self):
        gh = GhostHands()
        gh.submit("ana", D, expert_demo(D))
        lic = gh.license_dataset("robotco", 10_000)
        with self.assertRaises(FrozenInstanceError):
            gh.entries[0].score = 10_000  # type: ignore[misc]
        with self.assertRaises(TypeError):
            gh.entries[0].actions[0] = "wait"  # type: ignore[index]
        with self.assertRaises(TypeError):
            lic.royalties["ana"] = 999_999  # type: ignore[index]
        with self.assertRaises(TypeError):
            gh.reputation["ana"] = 100.0  # type: ignore[index]
        with self.assertRaises(TypeError):
            gh.earnings_cents["ana"] = 999_999  # type: ignore[index]
        self.assertEqual(gh.contributors(), {"ana": 94.5})

    def test_caller_mutating_submitted_list_does_not_change_entry(self):
        gh = GhostHands()
        actions = expert_demo(D)
        gh.submit("ana", D, actions)
        actions[:] = ["wait"]
        self.assertEqual(list(gh.entries[0].actions), expert_demo(D))

    # -- dataset hash / determinism -------------------------------------------
    def test_dataset_hash_tracks_contents_and_license(self):
        gh = GhostHands()
        empty_hash = gh.dataset_hash()
        gh.submit("ana", D, expert_demo(D))
        self.assertNotEqual(gh.dataset_hash(), empty_hash)
        lic = gh.license_dataset("robotco", 10_000)
        self.assertEqual(lic.dataset_hash, gh.dataset_hash())
        gh.submit("bima", D, beginner_demo(D))
        self.assertNotEqual(gh.dataset_hash(), lic.dataset_hash)

    def test_deterministic_repeated_runs(self):
        def run():
            gh = GhostHands()
            gh.submit("ana", D, expert_demo(D))
            gh.submit("bima", D, beginner_demo(D))
            lic = gh.license_dataset("robotco", 12_345)
            return gh.dataset_hash(), dict(lic.royalties), dict(gh.reputation)

        self.assertEqual(run(), run())


if __name__ == "__main__":
    unittest.main()
