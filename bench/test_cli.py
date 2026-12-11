import unittest
from contextlib import nullcontext, redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import bench
from agents import AGENTS


class StopBeforeBuild(Exception):
    pass


class SelectionTest(unittest.TestCase):
    def test_run_and_check_select_the_requested_harnesses(self):
        full = [name for name, agent in AGENTS.items() if agent.tier == "full"]
        partial = [name for name, agent in AGENTS.items() if agent.tier == "partial"]
        for command in ("run", "check"):
            for flags, expected in (
                ([], full),
                (["--partial"], partial),
                (["qwen-code"], ["qwen-code"]),
            ):
                with (
                    self.subTest(command=command, flags=flags),
                    patch.object(bench.host, "check"),
                    patch.object(bench.host, "exclusive", return_value=nullcontext()),
                    patch.object(bench, "build", side_effect=StopBeforeBuild) as build,
                    self.assertRaises(StopBeforeBuild),
                ):
                    bench.main([command, *flags])
                build.assert_called_once_with(expected, None, fetch=command == "check")

    def test_partial_rejects_explicit_selection_before_touching_host(self):
        for selection in (["qwen-code"], ["--recipe", "missing.toml"]):
            errors = StringIO()
            with (
                self.subTest(selection=selection),
                patch.object(bench.host, "check") as check,
                redirect_stderr(errors),
                self.assertRaises(SystemExit) as error,
            ):
                bench.main(["run", "--partial", *selection])
            self.assertEqual(error.exception.code, 2)
            self.assertIn("--partial cannot be combined", errors.getvalue())
            check.assert_not_called()


class RunFailureTest(unittest.TestCase):
    def test_only_partial_measurements_continue_after_a_failed_case(self):
        for agent, continues in (("qwen-code", True), ("omp", False)):
            cases = [{"id": name, "agent": agent} for name in ("first", "next")]
            images = {"agents": {agent: {"image_id": "image"}}}
            with (
                self.subTest(agent=agent),
                TemporaryDirectory() as tmp,
                patch.object(bench, "plan", return_value=cases),
                patch.object(bench, "warmups", return_value=[]),
                patch.object(bench.host, "machine", return_value={}),
                patch.object(bench.host, "stay_on_harness_core"),
                patch.object(bench, "terminal_settings", return_value={}),
                patch.object(bench, "report"),
                patch.object(bench, "replay", return_value=False),
                patch.object(
                    bench,
                    "execute",
                    side_effect=[{"status": "failed"}, {"status": "ok"}],
                ) as execute,
            ):
                out = Path(tmp) / "run"
                if continues:
                    bench.run(out, [agent], images, smoke=False, commit=None)
                else:
                    with self.assertRaisesRegex(RuntimeError, "Invalid sample"):
                        bench.run(out, [agent], images, smoke=False, commit=None)
                self.assertEqual(execute.call_count, 2 if continues else 1)
