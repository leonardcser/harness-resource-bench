import unittest
from collections import Counter

from agents import AGENTS
from plan import plan


class PlanTest(unittest.TestCase):
    def test_full_matrix(self):
        full = [name for name, agent in AGENTS.items() if agent.tier == "full"]
        self.assertEqual(len(full), 7)
        self.assertEqual(len(plan(full)), 329)
        self.assertEqual(len(plan(full, smoke=True)), 77)

    def test_partial_matrix(self):
        partial = [name for name, agent in AGENTS.items() if agent.tier == "partial"]
        self.assertIn("antigravity-cli", partial)
        for name in partial:
            has_tui = "tui" in AGENTS[name].commands
            for smoke in (True, False):
                with self.subTest(name=name, smoke=smoke):
                    cases = plan([name], smoke=smoke)
                    counts = {"start-memory": 1 if smoke else 10}
                    if has_tui:
                        counts["startup"] = counts["start-memory"]
                    self.assertEqual(
                        Counter(case["question"] for case in cases), counts
                    )
                    self.assertTrue(all(case["calls"] == 0 for case in cases))

    def test_mixed_matrix(self):
        cases = plan(["omp", "qwen-code"])
        self.assertEqual(len({case["id"] for case in cases}), len(cases))
        self.assertEqual(sum(case["question"] == "task" for case in cases), 18)
