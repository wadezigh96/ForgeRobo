"""Second workload class (shelf inspection), leaderboard, JSON export."""
import json
import tempfile
import unittest
from pathlib import Path

from skillforge import (
    CheatBot,
    GreedyBot,
    PathfinderPro,
    RentalMarket,
    SkillRegistry,
    Validator,
    export_exam_report,
    export_leaderboard_json,
    generate_inspection_task,
    leaderboard,
    run_inspection_episode,
)


def publish_three(registry):
    greedy = registry.publish("GreedySorter", "miner-ana", 40, GreedyBot)
    pro = registry.publish("PathfinderPro", "miner-bima", 120, PathfinderPro)
    cheat = registry.publish("OmniscientBot", "miner-citra", 200, CheatBot)
    return greedy, pro, cheat


class InspectionTaskTests(unittest.TestCase):
    def test_inspection_task_is_deterministic_and_solvable(self):
        task = generate_inspection_task(42, 3)
        self.assertEqual(task, generate_inspection_task(42, 3))
        self.assertEqual(len(task.checkpoints), 4)
        self.assertEqual(len(set(task.checkpoints)), 4)
        self.assertNotIn(task.start, task.checkpoints)
        self.assertGreater(task.optimal_steps, 0)

    def test_inspection_checkpoint_count_validated(self):
        for bad in (0, 7, True, 2.5):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    generate_inspection_task(1, 0, checkpoints=bad)

    def test_pathfinder_visits_every_checkpoint(self):
        result = run_inspection_episode(
            PathfinderPro(), generate_inspection_task(20261220, 0)
        )
        self.assertTrue(result.success)
        self.assertEqual(result.checkpoints_visited, result.checkpoints_total)
        self.assertEqual(result.checkpoints_total, 4)

    def test_idle_skill_fails_inspection(self):
        class WaitBot:
            def act(self, obs):
                return "wait"

        result = run_inspection_episode(
            WaitBot(), generate_inspection_task(1, 0), max_steps=20
        )
        self.assertFalse(result.success)
        self.assertLess(result.checkpoints_visited, result.checkpoints_total)

    def test_inspection_observation_exposes_checkpoints_not_map(self):
        from skillforge import InspectionEnv

        env = InspectionEnv(generate_inspection_task(1, 0))
        obs = env.observation()
        self.assertEqual(obs["workload"], "inspection")
        self.assertIn(obs["goal"], obs["checkpoints_remaining"])
        with self.assertRaises(PermissionError):
            obs["full_map"]


class InspectionExamTests(unittest.TestCase):
    def setUp(self):
        self.registry = SkillRegistry()
        self.greedy, self.pro, self.cheat = publish_three(self.registry)
        self.validator = Validator(secret_seed=20261220, episodes=20)

    def test_smart_skill_licensed_for_both_workloads(self):
        delivery = self.validator.examine(self.pro)
        inspection = self.validator.examine(self.pro, workload="inspection")
        self.assertTrue(delivery.licensed)
        self.assertTrue(inspection.licensed)
        self.assertEqual(inspection.success_rate, 1.0)
        self.assertEqual(self.pro.licensed_workloads, {"delivery", "inspection"})
        self.assertEqual(self.pro.exam_scores["inspection"], inspection.score)

    def test_greedy_and_cheat_fail_inspection(self):
        greedy = self.validator.examine(self.greedy, workload="inspection")
        cheat = self.validator.examine(self.cheat, workload="inspection")
        self.assertFalse(greedy.licensed)
        self.assertFalse(cheat.licensed)
        self.assertGreater(cheat.cheat_attempts, 0)

    def test_delivery_license_does_not_cover_inspection_rental(self):
        self.validator.examine(self.pro)  # delivery only
        market = RentalMarket(self.registry)
        with self.assertRaises(ValueError):
            market.rent_and_execute(
                self.pro.skill_id, "robot-1", "val-1", True, workload="inspection"
            )
        self.validator.examine(self.pro, workload="inspection")
        entry = market.rent_and_execute(
            self.pro.skill_id, "robot-1", "val-1", True, workload="inspection"
        )
        self.assertEqual(entry.workload, "inspection")
        self.assertEqual(entry.price_cents, 120)


class LeaderboardAndExportTests(unittest.TestCase):
    def setUp(self):
        self.registry = SkillRegistry()
        self.greedy, self.pro, self.cheat = publish_three(self.registry)
        validator = Validator(secret_seed=20261220, episodes=20)
        self.reports = {}
        for skill in (self.greedy, self.pro, self.cheat):
            self.reports[skill.skill_id] = validator.examine(skill)
            validator.examine(skill, workload="inspection")

    def test_leaderboard_ranks_by_exam_and_reputation(self):
        board = leaderboard(self.registry)
        self.assertEqual(
            [e.name for e in board], ["PathfinderPro", "GreedySorter", "OmniscientBot"]
        )
        self.assertEqual([e.rank for e in board], [1, 2, 3])
        top = board[0]
        self.assertTrue(top.licensed)
        self.assertEqual(top.licensed_workloads, ("delivery", "inspection"))
        self.assertAlmostEqual(
            top.combined_score,
            round(0.6 * top.exam_score + 0.4 * top.reputation, 1),
        )
        self.assertEqual(leaderboard(self.registry, limit=1)[0].name, "PathfinderPro")

    def test_leaderboard_reputation_can_sink_a_skill(self):
        market = RentalMarket(self.registry)
        for i in range(3):
            market.rent_and_execute(
                self.pro.skill_id, f"robot-{i}", "val-1", False
            )
        board = leaderboard(self.registry)
        self.assertLess(board[0].combined_score, self.pro.exam_score)

    def test_exam_report_exports_to_json(self):
        report = self.reports[self.pro.skill_id]
        data = json.loads(report.to_json())
        self.assertEqual(data["skill_id"], self.pro.skill_id)
        self.assertEqual(data["workload"], "delivery")
        self.assertEqual(data["code_hash"], self.pro.code_hash)
        self.assertTrue(data["licensed"])
        with tempfile.TemporaryDirectory() as tmp:
            path = export_exam_report(report, Path(tmp) / "report.json")
            on_disk = json.loads(Path(path).read_text())
            self.assertEqual(on_disk, data)

    def test_leaderboard_exports_to_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = export_leaderboard_json(self.registry, Path(tmp) / "board.json")
            data = json.loads(Path(path).read_text())
            self.assertEqual(len(data), 3)
            self.assertEqual(data[0]["name"], "PathfinderPro")
            self.assertEqual(
                data[0]["licensed_workloads"], ["delivery", "inspection"]
            )


if __name__ == "__main__":
    unittest.main()
