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
    leaderboard,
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


def collapse_reputation(registry, skill):
    market = RentalMarket(registry)
    for _ in range(10):
        if not skill.licensed:
            break
        market.rent_and_execute(skill.skill_id, "robot-1", "val-1", False)
    assert not skill.licensed
    return skill.reputation


class IdentityAttackTests(unittest.TestCase):
    def setUp(self):
        self.registry = SkillRegistry()
        self.pro = licensed_pro(self.registry)
        self.market = RentalMarket(self.registry)

    def test_case_variant_self_and_creator_validator_not_counted(self):
        before = self.pro.reputation
        entry = self.market.rent_and_execute(
            self.pro.skill_id, "MINER-BIMA", "val-1", True
        )
        self.assertTrue(entry.self_rental)
        self.assertFalse(entry.reputation_counted)
        entry = self.market.rent_and_execute(
            self.pro.skill_id, "robot-1", "Miner-Bima", True
        )
        self.assertFalse(entry.reputation_counted)
        self.assertEqual(self.pro.reputation, before)

    def test_renter_case_variants_share_diminishing_returns(self):
        gains = []
        for renter, validator in (
            ("robot-1", "VAL-1"),
            ("ROBOT-1", "val-1"),
            ("Robot-1", "Val-1"),
        ):
            before = self.pro.reputation
            self.market.rent_and_execute(self.pro.skill_id, renter, validator, True)
            gains.append(self.pro.reputation - before)
        self.assertGreater(gains[0], gains[1])
        self.assertGreater(gains[1], gains[2])
        # Validator case variants are one balance account, not three.
        self.assertEqual(self.market.balances["validator:val-1"], 3 * 24)
        self.assertNotIn("validator:VAL-1", self.market.balances)

    def test_validator_cannot_be_the_renter_for_reputation(self):
        before = self.pro.reputation
        entry = self.market.rent_and_execute(
            self.pro.skill_id, "robot-1", "ROBOT-1", True
        )
        self.assertFalse(entry.reputation_counted)
        self.assertEqual(self.pro.reputation, before)

    def test_invisible_and_absurd_identities_rejected(self):
        registry = SkillRegistry()
        for name, creator in (
            ("Sorter\u200b", "ana"),  # zero-width lookalike name
            ("Sorter", "ana\u200b"),
            ("x" * 129, "ana"),
            ("\ud800", "ana"),  # lone surrogate: breaks JSON export
            ("Sorter", "ana\x00"),
        ):
            with self.subTest(name=name, creator=creator):
                with self.assertRaises(ValueError):
                    registry.publish(name, creator, 50, GreedyBot)
        with self.assertRaises(ValueError):
            self.market.rent_and_execute(
                self.pro.skill_id, "robot\u200b-1", "val-1", True
            )

    def test_revoked_name_cannot_be_squatted_and_republish_inherits(self):
        collapsed = collapse_reputation(self.registry, self.pro)
        self.registry.revoke(self.pro.skill_id, "MINER-BIMA")
        with self.assertRaises(ValueError):
            self.registry.publish("pathfinderpro", "mallory", 120, PathfinderPro)
        republished = self.registry.publish(
            "PathfinderPro", "Miner-Bima", 120, PathfinderPro
        )
        self.assertEqual(republished.reputation, collapsed)
        self.assertEqual(republished.exam_count, self.pro.exam_count)
        self.assertEqual(republished.version, 2)


class ReputationWhitewashTests(unittest.TestCase):
    def test_code_swap_exam_does_not_reset_reputation(self):
        registry = SkillRegistry()
        pro = licensed_pro(registry)
        collapsed = collapse_reputation(registry, pro)

        class Pro2(PathfinderPro):
            pass

        pro.factory = Pro2  # different code, same skill
        report = Validator(secret_seed=20261220, episodes=20).examine(pro)
        self.assertTrue(report.licensed)
        self.assertEqual(pro.reputation, collapsed)

    def test_new_version_inherits_reputation_and_exam_count(self):
        registry = SkillRegistry()
        pro = licensed_pro(registry)
        collapsed = collapse_reputation(registry, pro)
        new = registry.publish_new_version(
            pro.skill_id, PathfinderPro, creator="miner-bima"
        )
        self.assertEqual(new.reputation, collapsed)
        self.assertEqual(new.exam_count, pro.exam_count)
        report = Validator(secret_seed=20261220, episodes=20).examine(new)
        self.assertTrue(report.licensed)
        self.assertEqual(new.reputation, collapsed)


class ExamReplayTests(unittest.TestCase):
    def test_fresh_validator_cannot_replay_round_zero(self):
        registry = SkillRegistry()
        pro = registry.publish("Pro", "ana", 120, PathfinderPro)
        first = Validator(secret_seed=99, episodes=20).examine(pro)
        second = Validator(secret_seed=99, episodes=20).examine(pro)
        third = Validator(secret_seed=99, episodes=20).examine(pro)
        self.assertEqual(
            (first.exam_round, second.exam_round, third.exam_round), (0, 1, 2)
        )

    def test_singleton_factory_fails_exam(self):
        class Shared:
            def __init__(self):
                self.inner = PathfinderPro()

            def act(self, obs):
                return self.inner.act(obs)

        shared = Shared()
        registry = SkillRegistry()
        skill = registry.publish("Shared", "ana", 50, lambda: shared)
        report = Validator(secret_seed=20261220, episodes=20).examine(skill)
        self.assertFalse(report.licensed)
        self.assertTrue(any("same policy instance" in r for r in report.reasons))

    def test_too_few_episodes_cannot_license(self):
        for episodes in (1, 5, 9):
            with self.subTest(episodes=episodes):
                registry = SkillRegistry()
                pro = registry.publish("Pro", "ana", 120, PathfinderPro)
                report = Validator(
                    secret_seed=20261220, episodes=episodes
                ).examine(pro)
                self.assertFalse(report.licensed)
                self.assertTrue(
                    any("licensing requires" in r for r in report.reasons)
                )


class CodeHashAttackTests(unittest.TestCase):
    def test_monkeypatched_method_suspends_license(self):
        registry = SkillRegistry()
        pro = licensed_pro(registry)
        market = RentalMarket(registry)
        original = PathfinderPro.act
        PathfinderPro.act = lambda self, obs: "wait"  # noqa: E731
        try:
            with self.assertRaises(ValueError):
                market.rent_and_execute(pro.skill_id, "robot-1", "val-1", True)
        finally:
            PathfinderPro.act = original
        self.assertFalse(pro.licensed)
        self.assertEqual(market.total_paid_cents(), 0)

    def test_class_attribute_tweak_suspends_license(self):
        class Tunable(PathfinderPro):
            aggression = 1

        registry = SkillRegistry()
        skill = registry.publish("Tunable", "ana", 120, Tunable)
        Validator(secret_seed=20261220, episodes=20).examine(skill)
        self.assertTrue(skill.licensed)
        Tunable.aggression = 999
        with self.assertRaises(ValueError):
            RentalMarket(registry).rent_and_execute(
                skill.skill_id, "robot-1", "val-1", True
            )
        self.assertFalse(skill.licensed)


class ProcessKillTests(unittest.TestCase):
    def test_systemexit_and_keyboardinterrupt_skill_fails_episode(self):
        for exc in (SystemExit, KeyboardInterrupt):
            with self.subTest(exc=exc.__name__):

                class Boom:
                    def act(self, obs, exc=exc):
                        raise exc()

                result = run_episode(Boom(), generate_task(1, 0))
                self.assertFalse(result.success)
                self.assertEqual(result.error, f"skill_error:{exc.__name__}")

    def test_systemexit_factory_fails_exam_not_validator(self):
        def exit_factory():
            raise SystemExit(1)

        registry = SkillRegistry()
        skill = registry.publish("Exit", "ana", 10, exit_factory)
        report = Validator(secret_seed=1, episodes=2).examine(skill)
        self.assertFalse(report.licensed)
        self.assertEqual(report.successes, 0)


class ParameterAttackTests(unittest.TestCase):
    def test_invalid_time_budgets_rejected(self):
        for bad in (float("nan"), float("inf"), -1, 0, True, 61, 10**9):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    Validator(secret_seed=1, episodes=20, time_budget=bad)
                with self.assertRaises(ValueError):
                    run_episode(GreedyBot(), generate_task(1, 0), time_budget=bad)

    def test_invalid_seed_episode_and_round_rejected(self):
        # String seeds/episodes used to collide in task derivation:
        # generate_task("1:2", 3) == generate_task(1, "2:3").
        for args, kwargs in (
            (("1:2", 3), {}),
            ((1, "2:3"), {}),
            ((True, 0), {}),
            ((1, -1), {}),
            ((1, 1.5), {}),
            ((1, 0), {"exam_round": -1}),
            ((1, 0), {"exam_round": True}),
        ):
            with self.subTest(args=args, kwargs=kwargs):
                with self.assertRaises(ValueError):
                    generate_task(*args, **kwargs)
        for bad_seed in ("secret", True, 1.5, None):
            with self.subTest(bad_seed=bad_seed):
                with self.assertRaises(ValueError):
                    Validator(secret_seed=bad_seed, episodes=20)

    def test_expected_price_bool_and_float_rejected(self):
        registry = SkillRegistry()
        pro = licensed_pro(registry)
        market = RentalMarket(registry)
        for bad in (True, 120.0, "120", 0, -5):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    market.rent_and_execute(
                        pro.skill_id,
                        "robot-1",
                        "val-1",
                        True,
                        expected_price_cents=bad,
                    )
        self.assertEqual(market.total_paid_cents(), 0)

    def test_leaderboard_limit_and_nan_state(self):
        import json

        registry = SkillRegistry()
        pro = licensed_pro(registry)
        for bad_limit in (-1, True, 1.5, "3"):
            with self.subTest(bad_limit=bad_limit):
                with self.assertRaises(ValueError):
                    leaderboard(registry, limit=bad_limit)
        pro.reputation = float("nan")
        entry = leaderboard(registry)[0]
        self.assertIsNone(entry.reputation)
        self.assertNotIn("NaN", json.dumps(entry.to_dict()))
        pro.exam_score = float("nan")
        self.assertEqual(leaderboard(registry), [])


class MarketStateAttackTests(unittest.TestCase):
    def setUp(self):
        self.registry = SkillRegistry()
        self.pro = licensed_pro(self.registry)
        self.market = RentalMarket(self.registry)

    def test_execution_id_replay_refused(self):
        self.market.rent_and_execute(
            self.pro.skill_id, "robot-1", "val-1", False, execution_id="exec-1"
        )
        with self.assertRaises(ValueError):
            self.market.rent_and_execute(
                self.pro.skill_id, "robot-1", "val-1", False, execution_id="exec-1"
            )
        self.assertEqual(self.market.total_paid_cents(), 120)
        self.assertEqual(len(self.market.ledger), 1)

    def test_ledger_and_balances_are_copies(self):
        self.market.rent_and_execute(self.pro.skill_id, "robot-1", "val-1", True)
        self.market.balances.clear()
        with self.assertRaises(AttributeError):
            self.market.ledger.clear()  # tuple snapshot, no mutator
        self.assertEqual(self.market.total_paid_cents(), 120)
        self.assertEqual(self.market.balances["creator:miner-bima"], 84)
        self.assertEqual(len(self.market.ledger), 1)

    def test_nan_reputation_refuses_rental_and_suspends(self):
        self.pro.reputation = float("nan")
        with self.assertRaises(ValueError):
            self.market.rent_and_execute(self.pro.skill_id, "robot-1", "val-1", False)
        self.assertFalse(self.pro.licensed)
        self.assertEqual(self.market.total_paid_cents(), 0)


class RoyaltyTieTests(unittest.TestCase):
    def test_split_royalty_ties_favour_creator_exactly(self):
        # Exact shares: 2c -> 1.4/0.4/0.2 (creator/validator tie at .4),
        # 8c -> 5.6/1.6/0.8, 18c -> 12.6/3.6/1.8. Float arithmetic used
        # to break these ties the wrong way.
        self.assertEqual(split_royalty(2), (2, 0, 0))
        self.assertEqual(split_royalty(8), (6, 1, 1))
        self.assertEqual(split_royalty(18), (13, 3, 2))


class ObservationKeyAttackTests(unittest.TestCase):
    def test_case_variant_forbidden_logged_and_hostile_key_safe(self):
        from skillforge.environment import WarehouseEnv

        env = WarehouseEnv(generate_task(1, 0))
        obs = env.observation()
        with self.assertRaises(PermissionError):
            obs["FULL_MAP"]
        with self.assertRaises(PermissionError):
            obs.get("Full_Map")
        with self.assertRaises(KeyError):
            obs[["full_map"]]  # unhashable: no TypeError, no hashing
        self.assertEqual(env.access_log, ["FULL_MAP", "Full_Map"])

    def test_unknown_skill_id_types_raise_keyerror(self):
        registry = SkillRegistry()
        for bad in (["skill-001"], None, 42, {"id": 1}):
            with self.subTest(bad=type(bad).__name__):
                with self.assertRaises(KeyError):
                    registry.get(bad)


if __name__ == "__main__":
    unittest.main()
