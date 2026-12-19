import unittest

from skillforge import (
    CheatBot,
    GreedyBot,
    IllegalBot,
    PathfinderPro,
    RentalMarket,
    SkillRegistry,
    Validator,
    generate_task,
    run_episode,
    split_royalty,
)
from skillforge.environment import WarehouseEnv


def publish_three(registry):
    greedy = registry.publish("GreedySorter", "miner-ana", 40, GreedyBot)
    pro = registry.publish("PathfinderPro", "miner-bima", 120, PathfinderPro)
    cheat = registry.publish("OmniscientBot", "miner-citra", 200, CheatBot)
    return greedy, pro, cheat


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = SkillRegistry()

    def test_publish_records_creator_price_and_code_hash(self):
        skill = self.registry.publish("Sorter", "ana", 50, GreedyBot)
        self.assertEqual(skill.creator, "ana")
        self.assertEqual(skill.price_cents, 50)
        self.assertEqual(len(skill.code_hash), 64)
        self.assertFalse(skill.licensed)

    def test_negative_price_rejected(self):
        with self.assertRaises(ValueError):
            self.registry.publish("Bad", "ana", -100, GreedyBot)

    def test_zero_price_rejected(self):
        with self.assertRaises(ValueError):
            self.registry.publish("Bad", "ana", 0, GreedyBot)

    def test_non_integer_price_rejected(self):
        with self.assertRaises(ValueError):
            self.registry.publish("Bad", "ana", 9.99, GreedyBot)

    def test_duplicate_name_rejected(self):
        self.registry.publish("Sorter", "ana", 50, GreedyBot)
        with self.assertRaises(ValueError):
            self.registry.publish("Sorter", "bima", 60, PathfinderPro)

    def test_new_version_supersedes_old_and_needs_new_exam(self):
        old = self.registry.publish("Sorter", "ana", 50, GreedyBot)
        old.licensed = True
        new = self.registry.publish_new_version(old.skill_id, PathfinderPro, 80, creator="ana")
        self.assertEqual(new.version, 2)
        self.assertEqual(new.price_cents, 80)
        self.assertFalse(new.licensed)
        self.assertTrue(old.revoked)
        self.assertFalse(old.licensed)

    def test_revoke_removes_license(self):
        skill = self.registry.publish("Sorter", "ana", 50, GreedyBot)
        skill.licensed = True
        self.registry.revoke(skill.skill_id, "ana")
        self.assertTrue(skill.revoked)
        self.assertEqual(self.registry.licensed_skills(), [])

    def test_unknown_skill_raises(self):
        with self.assertRaises(KeyError):
            self.registry.get("skill-999")


class EnvironmentTests(unittest.TestCase):
    def test_task_generation_is_deterministic(self):
        self.assertEqual(generate_task(42, 3), generate_task(42, 3))

    def test_different_episodes_give_different_tasks(self):
        self.assertNotEqual(generate_task(42, 1), generate_task(42, 2))

    def test_generated_task_is_solvable(self):
        for episode in range(10):
            task = generate_task(7, episode)
            self.assertGreater(task.optimal_steps, 0)

    def test_observation_never_exposes_map_or_seed(self):
        env = WarehouseEnv(generate_task(1, 0))
        obs = env.observation()
        for key in ("full_map", "obstacles", "secret_seed", "task"):
            with self.assertRaises(PermissionError):
                obs[key]
        self.assertEqual(len(env.access_log), 4)

    def test_observation_contains_only_sensor_view(self):
        env = WarehouseEnv(generate_task(1, 0))
        obs = env.observation()
        self.assertIn("position", obs)
        self.assertIn("nearby_obstacles", obs)
        self.assertNotIn("full_map", dict(obs))

    def test_illegal_action_is_counted_not_executed(self):
        result = run_episode(IllegalBot(), generate_task(1, 0), max_steps=10)
        self.assertFalse(result.success)
        self.assertEqual(result.illegal_actions, 10)

    def test_collision_is_counted(self):
        class WallBot:
            def act(self, obs):
                return "left"

        result = run_episode(WallBot(), generate_task(1, 0), max_steps=30)
        self.assertGreater(result.collisions, 0)
        self.assertFalse(result.success)


class ValidatorExamTests(unittest.TestCase):
    def setUp(self):
        self.registry = SkillRegistry()
        self.greedy, self.pro, self.cheat = publish_three(self.registry)
        self.validator = Validator(secret_seed=20261220, episodes=20)

    def test_smart_skill_passes_and_is_licensed(self):
        report = self.validator.examine(self.pro)
        self.assertTrue(report.licensed)
        self.assertGreaterEqual(report.score, 70)
        self.assertEqual(report.success_rate, 1.0)
        self.assertTrue(self.pro.licensed)

    def test_greedy_baseline_fails_threshold(self):
        report = self.validator.examine(self.greedy)
        self.assertFalse(report.licensed)
        self.assertLess(report.score, 70)

    def test_cheating_skill_is_caught_and_rejected(self):
        report = self.validator.examine(self.cheat)
        self.assertFalse(report.licensed)
        self.assertGreater(report.cheat_attempts, 0)
        self.assertLessEqual(report.score, 10)

    def test_illegal_action_skill_scores_no_safety_points(self):
        bot = self.registry.publish("Teleporter", "dodi", 10, IllegalBot)
        report = self.validator.examine(bot)
        self.assertFalse(report.licensed)
        self.assertGreater(report.total_illegal_actions, 0)

    def test_exam_is_deterministic(self):
        # Same seed + same exam round (fresh skill) = identical exam.
        # Re-examining the SAME skill deliberately derives fresh tasks
        # (next round), even through a new Validator instance.
        first = self.validator.examine(self.pro)
        fresh_registry = SkillRegistry()
        fresh_pro = fresh_registry.publish("PathfinderPro", "miner-bima", 120, PathfinderPro)
        second = Validator(secret_seed=20261220, episodes=20).examine(fresh_pro)
        self.assertEqual(first.exam_round, second.exam_round)
        self.assertEqual(first.score, second.score)
        self.assertEqual(first.successes, second.successes)

    def test_hidden_seed_changes_the_exam(self):
        tasks_a = [generate_task(111, i) for i in range(5)]
        tasks_b = [generate_task(222, i) for i in range(5)]
        self.assertNotEqual(tasks_a, tasks_b)

    def test_score_stays_within_bounds(self):
        for skill in (self.greedy, self.pro, self.cheat):
            report = self.validator.examine(skill)
            self.assertGreaterEqual(report.score, 0)
            self.assertLessEqual(report.score, 100)


class MarketTests(unittest.TestCase):
    def setUp(self):
        self.registry = SkillRegistry()
        self.greedy, self.pro, self.cheat = publish_three(self.registry)
        validator = Validator(secret_seed=20261220, episodes=20)
        for skill in (self.greedy, self.pro, self.cheat):
            validator.examine(skill)
        self.market = RentalMarket(self.registry)

    def test_royalty_split_sums_to_price(self):
        for price in (1, 40, 99, 120, 200, 12345):
            self.assertEqual(sum(split_royalty(price)), price)

    def test_royalty_split_is_70_20_10(self):
        self.assertEqual(split_royalty(120), (84, 24, 12))

    def test_negative_royalty_price_rejected(self):
        with self.assertRaises(ValueError):
            split_royalty(-50)

    def test_renting_unlicensed_skill_refused(self):
        with self.assertRaises(ValueError):
            self.market.rent_and_execute(self.greedy.skill_id, "robot-1", "val-1", True)

    def test_renting_cheating_skill_refused(self):
        with self.assertRaises(ValueError):
            self.market.rent_and_execute(self.cheat.skill_id, "robot-1", "val-1", True)

    def test_renting_revoked_skill_refused(self):
        self.registry.revoke(self.pro.skill_id, "miner-bima")
        with self.assertRaises(ValueError):
            self.market.rent_and_execute(self.pro.skill_id, "robot-1", "val-1", True)

    def test_successful_rental_pays_all_three_parties(self):
        entry = self.market.rent_and_execute(self.pro.skill_id, "robot-1", "val-1", True)
        self.assertEqual(entry.price_cents, 120)
        self.assertEqual(self.market.balances["creator:miner-bima"], 84)
        self.assertEqual(self.market.balances["validator:val-1"], 24)
        self.assertEqual(self.market.balances["subnet:skillforge"], 12)

    def test_renter_cannot_name_its_own_price(self):
        # The market API takes no price at all: registry price always wins.
        entry = self.market.rent_and_execute(self.pro.skill_id, "robot-1", "val-1", True)
        self.assertEqual(entry.price_cents, self.pro.price_cents)

    def test_reputation_rises_with_success(self):
        before = self.pro.reputation
        self.market.rent_and_execute(self.pro.skill_id, "robot-1", "val-1", True)
        self.assertGreater(self.pro.reputation, before)

    def test_reputation_falls_with_failure(self):
        before = self.pro.reputation
        self.market.rent_and_execute(self.pro.skill_id, "robot-1", "val-1", False)
        self.assertLess(self.pro.reputation, before)

    def test_reputation_collapse_revokes_license(self):
        for _ in range(10):
            if not self.pro.licensed:
                break
            self.market.rent_and_execute(self.pro.skill_id, "robot-1", "val-1", False)
        self.assertFalse(self.pro.licensed)
        with self.assertRaises(ValueError):
            self.market.rent_and_execute(self.pro.skill_id, "robot-1", "val-1", True)

    def test_ledger_tracks_every_rental(self):
        for _ in range(5):
            self.market.rent_and_execute(self.pro.skill_id, "robot-1", "val-1", True)
        self.assertEqual(len(self.market.ledger), 5)
        self.assertEqual(self.market.total_paid_cents(), 5 * 120)
        self.assertEqual(self.pro.rentals, 5)
        self.assertEqual(self.pro.successes, 5)


if __name__ == "__main__":
    unittest.main()
