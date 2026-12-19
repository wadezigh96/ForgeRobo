"""Attack tests: every test here is an exploit that worked (or would have
worked) against the unhardened prototype, now required to fail safely."""
import time
import unittest

from skillforge import (
    CheatBot,
    GreedyBot,
    MAX_PRICE_CENTS,
    PathfinderPro,
    RentalMarket,
    SkillRegistry,
    Validator,
    generate_task,
    run_episode,
    split_royalty,
)


def licensed_pro(registry):
    pro = registry.publish("PathfinderPro", "miner-bima", 120, PathfinderPro)
    Validator(secret_seed=20261220, episodes=20).examine(pro)
    assert pro.licensed
    return pro


class TimeoutTests(unittest.TestCase):
    def test_infinite_loop_skill_times_out_instead_of_hanging_validator(self):
        class LoopBot:
            def act(self, obs):
                while True:
                    pass

        start = time.monotonic()
        result = run_episode(LoopBot(), generate_task(1, 0), time_budget=0.3)
        self.assertLess(time.monotonic() - start, 3)
        self.assertTrue(result.timed_out)
        self.assertEqual(result.error, "timeout")
        self.assertFalse(result.success)

    def test_sleeping_skill_times_out(self):
        class SlowBot:
            def act(self, obs):
                time.sleep(30)
                return "wait"

        result = run_episode(SlowBot(), generate_task(1, 0), time_budget=0.3)
        self.assertTrue(result.timed_out)
        self.assertFalse(result.success)

    def test_skill_cannot_swallow_timeout_with_except_exception(self):
        class SwallowBot:
            def act(self, obs):
                try:
                    while True:
                        pass
                except Exception:
                    return "wait"

        result = run_episode(SwallowBot(), generate_task(1, 0), time_budget=0.3)
        self.assertTrue(result.timed_out)

    def test_hanging_factory_fails_exam_not_validator(self):
        def hang_factory():
            while True:
                pass

        registry = SkillRegistry()
        skill = registry.publish("Hang", "ana", 10, hang_factory)
        report = Validator(secret_seed=1, episodes=2, time_budget=0.2).examine(skill)
        self.assertFalse(report.licensed)
        self.assertEqual(report.timed_out_episodes, 2)

    def test_crashing_factory_fails_exam_not_validator(self):
        def bad_factory():
            raise RuntimeError("boom")

        registry = SkillRegistry()
        skill = registry.publish("Bad", "ana", 10, bad_factory)
        report = Validator(secret_seed=1, episodes=3).examine(skill)
        self.assertFalse(report.licensed)
        self.assertEqual(report.successes, 0)

    def test_crashing_skill_fails_episode_cleanly(self):
        class CrashBot:
            def act(self, obs):
                raise RuntimeError("boom")

        result = run_episode(CrashBot(), generate_task(1, 0))
        self.assertFalse(result.success)
        self.assertEqual(result.error, "skill_error:RuntimeError")


class ObservationAttackTests(unittest.TestCase):
    def test_observation_is_immutable(self):
        from skillforge.environment import WarehouseEnv

        env = WarehouseEnv(generate_task(1, 0))
        obs = env.observation()
        with self.assertRaises(TypeError):
            obs["position"] = (0, 0)
        with self.assertRaises(TypeError):
            del obs["position"]
        with self.assertRaises(AttributeError):
            obs.position = (0, 0)
        self.assertEqual(obs["position"], env.pos)

    def test_skill_cannot_erase_its_cheat_evidence(self):
        class SneakyBot:
            def act(self, obs):
                try:
                    obs["full_map"]
                except PermissionError:
                    pass
                try:
                    obs._access_log.clear()  # no such attribute anymore
                except AttributeError:
                    pass
                return "wait"

        result = run_episode(SneakyBot(), generate_task(1, 0), max_steps=3)
        # Every peek is recorded; none can be erased.
        self.assertEqual(result.cheat_attempts, ["full_map"] * 3)
        self.assertFalse(result.success)

    def test_wrong_return_types_are_illegal_not_crashes(self):
        class Evil:
            def __eq__(self, other):
                raise RuntimeError("eq boom")

            __hash__ = object.__hash__

        for bad in (None, 42, ["up"], {"action": "up"}, Evil(), b"up"):
            with self.subTest(bad=type(bad).__name__):

                class BadBot:
                    def act(self, obs, bad=bad):
                        return bad

                result = run_episode(BadBot(), generate_task(1, 0), max_steps=3)
                self.assertEqual(result.illegal_actions, 3)
                self.assertFalse(result.success)

    def test_str_subclass_action_is_illegal(self):
        class EvilStr(str):
            pass

        class Bot:
            def act(self, obs):
                return EvilStr("up")

        result = run_episode(Bot(), generate_task(1, 0), max_steps=2)
        self.assertEqual(result.illegal_actions, 2)


class MarketAttackTests(unittest.TestCase):
    def setUp(self):
        self.registry = SkillRegistry()
        self.pro = licensed_pro(self.registry)
        self.market = RentalMarket(self.registry)

    def test_self_rental_cannot_raise_reputation(self):
        before = self.pro.reputation
        entry = self.market.rent_and_execute(
            self.pro.skill_id, "miner-bima", "validator-1", True
        )
        self.assertTrue(entry.self_rental)
        self.assertFalse(entry.reputation_counted)
        self.assertEqual(self.pro.reputation, before)
        self.assertEqual(self.pro.successes, 0)
        # Payment still splits: wash trading costs the 30% royalty cut.
        self.assertEqual(self.market.total_paid_cents(), 120)

    def test_creator_validated_rental_cannot_move_reputation(self):
        before = self.pro.reputation
        entry = self.market.rent_and_execute(
            self.pro.skill_id, "robot-1", "miner-bima", True
        )
        self.assertFalse(entry.reputation_counted)
        self.assertEqual(self.pro.reputation, before)

    def test_repeated_success_from_same_renter_counts_less(self):
        start = self.pro.reputation
        self.market.rent_and_execute(self.pro.skill_id, "robot-1", "val-1", True)
        first_gain = self.pro.reputation - start
        mid = self.pro.reputation
        self.market.rent_and_execute(self.pro.skill_id, "robot-1", "val-1", True)
        second_gain = self.pro.reputation - mid
        self.assertGreater(first_gain, 0)
        self.assertLess(second_gain, first_gain)

    def test_code_swap_after_license_suspends_and_refuses_rental(self):
        self.pro.factory = CheatBot
        with self.assertRaises(ValueError):
            self.market.rent_and_execute(self.pro.skill_id, "robot-1", "val-1", True)
        self.assertFalse(self.pro.licensed)
        self.assertEqual(self.market.total_paid_cents(), 0)
        # Restoring the examined code + fresh exam re-licenses it.
        self.pro.factory = PathfinderPro
        report = Validator(secret_seed=20261220, episodes=20).examine(self.pro)
        self.assertTrue(report.licensed)
        entry = self.market.rent_and_execute(self.pro.skill_id, "robot-1", "val-1", True)
        self.assertEqual(entry.price_cents, 120)

    def test_manually_flagged_license_without_exam_cannot_rent(self):
        skill = self.registry.publish("Fake", "ana", 50, PathfinderPro)
        skill.licensed = True  # no exam, no licensed code hash
        with self.assertRaises(ValueError):
            self.market.rent_and_execute(skill.skill_id, "robot-1", "val-1", True)

    def test_renter_can_pin_expected_price(self):
        with self.assertRaises(ValueError):
            self.market.rent_and_execute(
                self.pro.skill_id, "robot-1", "val-1", True, expected_price_cents=1
            )
        entry = self.market.rent_and_execute(
            self.pro.skill_id, "robot-1", "val-1", True, expected_price_cents=120
        )
        self.assertEqual(entry.price_cents, 120)

    def test_mutated_absurd_price_refused_at_rental(self):
        for bad_price in (True, 10**30, 9.99, -5):
            with self.subTest(bad_price=bad_price):
                self.pro.price_cents = bad_price
                with self.assertRaises(ValueError):
                    self.market.rent_and_execute(
                        self.pro.skill_id, "robot-1", "val-1", True
                    )
        self.pro.price_cents = 120

    def test_non_bool_success_and_empty_identities_refused(self):
        for kwargs in (
            dict(renter="", validator="val-1", success=True),
            dict(renter="robot-1", validator=" ", success=True),
            dict(renter="robot-1", validator="val-1", success="yes"),
            dict(renter="robot-1", validator="val-1", success=1),
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    self.market.rent_and_execute(self.pro.skill_id, **kwargs)


class PriceAndRoyaltyTests(unittest.TestCase):
    def test_publish_rejects_bool_huge_float_and_string_prices(self):
        registry = SkillRegistry()
        for bad in (True, MAX_PRICE_CENTS + 1, 10**30, 9.99, "50"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    registry.publish("Bad", "ana", bad, GreedyBot)

    def test_new_version_rejects_bool_price(self):
        registry = SkillRegistry()
        skill = registry.publish("Sorter", "ana", 50, GreedyBot)
        with self.assertRaises(ValueError):
            registry.publish_new_version(
                skill.skill_id, GreedyBot, True, creator="ana"
            )

    def test_split_royalty_rejects_non_integer_prices(self):
        for bad in (True, 99.9, 0, -1, MAX_PRICE_CENTS + 1, "120"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    split_royalty(bad)

    def test_split_royalty_never_creates_or_destroys_a_cent(self):
        for price in range(1, 501):
            parts = split_royalty(price)
            self.assertEqual(sum(parts), price)
            for part, share in zip(parts, (70, 20, 10)):
                self.assertLess(abs(part - price * share / 100), 1)

    def test_split_royalty_tiny_prices(self):
        self.assertEqual(split_royalty(1), (1, 0, 0))
        self.assertEqual(split_royalty(3), (2, 1, 0))
        self.assertEqual(split_royalty(99), (69, 20, 10))
        self.assertEqual(split_royalty(120), (84, 24, 12))


class RegistryAttackTests(unittest.TestCase):
    def test_only_creator_can_revoke_or_version(self):
        registry = SkillRegistry()
        skill = registry.publish("Sorter", "ana", 50, GreedyBot)
        with self.assertRaises(PermissionError):
            registry.revoke(skill.skill_id, "mallory")
        with self.assertRaises(PermissionError):
            registry.publish_new_version(
                skill.skill_id, PathfinderPro, creator="mallory"
            )
        self.assertFalse(skill.revoked)

    def test_duplicate_name_whitespace_and_case_variants_rejected(self):
        registry = SkillRegistry()
        registry.publish("Sorter", "ana", 50, GreedyBot)
        for variant in (" Sorter ", "sorter", "SORTER"):
            with self.subTest(variant=variant):
                with self.assertRaises(ValueError):
                    registry.publish(variant, "bima", 60, PathfinderPro)

    def test_publish_rejects_bad_identity_and_factory(self):
        registry = SkillRegistry()
        for name, creator, factory in (
            ("", "ana", GreedyBot),
            ("Sorter", "  ", GreedyBot),
            (123, "ana", GreedyBot),
            ("Sorter", None, GreedyBot),
            ("Sorter", "ana", None),
            ("Sorter", "ana", "not-callable"),
        ):
            with self.subTest(name=name, creator=creator):
                with self.assertRaises(ValueError):
                    registry.publish(name, creator, 50, factory)


class ExamIntegrityTests(unittest.TestCase):
    def test_reexam_uses_fresh_tasks_not_memorised_ones(self):
        round0 = [generate_task(99, i, exam_round=0) for i in range(5)]
        round1 = [generate_task(99, i, exam_round=1) for i in range(5)]
        self.assertNotEqual(round0, round1)
        registry = SkillRegistry()
        pro = registry.publish("Pro", "bima", 120, PathfinderPro)
        validator = Validator(secret_seed=99, episodes=5)
        self.assertEqual(validator.examine(pro).exam_round, 0)
        self.assertEqual(validator.examine(pro).exam_round, 1)

    def test_reexam_does_not_reset_collapsed_reputation(self):
        registry = SkillRegistry()
        pro = licensed_pro(registry)
        market = RentalMarket(registry)
        for _ in range(10):
            if not pro.licensed:
                break
            market.rent_and_execute(pro.skill_id, "robot-1", "val-1", False)
        self.assertFalse(pro.licensed)
        collapsed = pro.reputation
        report = Validator(secret_seed=20261220, episodes=20).examine(pro)
        self.assertTrue(report.licensed)  # re-qualified by a fresh exam
        self.assertEqual(pro.reputation, collapsed)  # history not erased

    def test_code_changed_before_exam_is_examined_as_new_code(self):
        registry = SkillRegistry()
        skill = registry.publish("Sneaky", "ana", 50, GreedyBot)
        skill.factory = PathfinderPro  # swap before any exam
        report = Validator(secret_seed=20261220, episodes=20).examine(skill)
        self.assertTrue(report.licensed)
        self.assertEqual(skill.code_hash, report.code_hash)
        self.assertTrue(any("code changed" in r for r in report.reasons))

    def test_cheating_in_one_workload_strips_all_licenses(self):
        class TwoFaced(PathfinderPro):
            def act(self, obs):
                if obs["workload"] == "inspection":
                    return obs["full_map"]
                return super().act(obs)

        registry = SkillRegistry()
        skill = registry.publish("TwoFaced", "ana", 50, TwoFaced)
        validator = Validator(secret_seed=20261220, episodes=20)
        self.assertTrue(validator.examine(skill).licensed)
        report = validator.examine(skill, workload="inspection")
        self.assertFalse(report.licensed)
        self.assertFalse(skill.licensed)
        self.assertEqual(skill.licensed_workloads, set())

    def test_invalid_exam_and_episode_parameters_rejected(self):
        registry = SkillRegistry()
        skill = registry.publish("Sorter", "ana", 50, GreedyBot)
        with self.assertRaises(ValueError):
            Validator(secret_seed=1, episodes=0)
        with self.assertRaises(ValueError):
            Validator(secret_seed=1, episodes=20).examine(skill, workload="flying")
        for bad_steps in (0, -1, True, 10**9):
            with self.subTest(bad_steps=bad_steps):
                with self.assertRaises(ValueError):
                    run_episode(GreedyBot(), generate_task(1, 0), max_steps=bad_steps)
        with self.assertRaises(ValueError):
            generate_task(1, 0, width=2)
        with self.assertRaises(ValueError):
            generate_task(1, 0, width=1000)


if __name__ == "__main__":
    unittest.main()
