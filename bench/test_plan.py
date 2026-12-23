import unittest
from collections import Counter

from agents import AGENTS
from plan import plan


class PlanTest(unittest.TestCase):
    def test_full_matrix(self):
        full = [name for name, agent in AGENTS.items() if agent.tier == "full"]
        self.assertEqual(len(full), 7)
        cases = plan(full, full=True)
        self.assertEqual(len(cases), 189)
        self.assertEqual(len(plan(full, smoke=True, full=True)), 63)
        self.assertEqual(
            {c["rate"] for c in cases if c["question"] == "task"},
            {30, 60, 120, 250, 1000},
        )

    def test_quick_pairs_each_cold_launch_with_a_warm_launch(self):
        for smoke in (True, False):
            cases = plan(AGENTS, smoke=smoke)
            self.assertEqual(len({c["id"] for c in cases}), len(cases))
            self.assertTrue(all(c["calls"] == 0 for c in cases))
            for agent, spec in AGENTS.items():
                repeats = 1 if smoke else 10
                counts = {}
                if "headless" in spec.commands:
                    counts |= {"start-memory": repeats, "start-warm": repeats}
                if "tui" in spec.commands:
                    counts["startup"] = repeats
                self.assertEqual(
                    Counter(c["question"] for c in cases if c["agent"] == agent), counts
                )
            for i, case in enumerate(cases):
                if case["question"] == "start-warm":
                    cold = cases[i - 1]
                    self.assertEqual(cold["question"], "start-memory")
                    self.assertEqual(cold["agent"], case["agent"])
                    self.assertEqual(cold["repeat"], case["repeat"])
