import json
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
        for command in ("run", "check"):
            for flags, expected in (
                ([], list(AGENTS)),
                (["--full"], full),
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

    def test_full_rejects_unsupported_agents_before_touching_host(self):
        for selection in (["qwen-code"], ["omp", "qwen-code"]):
            errors = StringIO()
            with (
                self.subTest(selection=selection),
                patch.object(bench.host, "check") as check,
                redirect_stderr(errors),
                self.assertRaises(SystemExit) as error,
            ):
                bench.main(["run", "--full", *selection])
            self.assertEqual(error.exception.code, 2)
            self.assertIn("quick only", errors.getvalue())
            check.assert_not_called()


class RunFailureTest(unittest.TestCase):
    def test_failed_cold_launch_leaves_warm_unmeasured(self):
        agent = "omp"
        images = {"agents": {agent: {"image_id": "image"}}}

        def launch(case, path, *_):
            path.mkdir(parents=True)
            if case["question"] == "startup":
                result = {"status": "ok", "checkpoints": [], "first_launch_dirs": {}}
            else:
                result = {"status": "failed"}
            bench.save(path / "result.json", result)
            return result

        with (
            TemporaryDirectory() as tmp,
            patch.object(bench.host, "machine", return_value={}),
            patch.object(bench.host, "stay_on_harness_core"),
            patch.object(bench, "terminal_settings", return_value={}),
            patch.object(bench, "execute", side_effect=launch),
        ):
            out = Path(tmp) / "run"
            with self.assertRaisesRegex(RuntimeError, "Setup check failed"):
                bench.run(out, [agent], images, smoke=True, commit=None)
            summary = json.loads((out / "summary.json").read_text())
            self.assertEqual(
                [r["status"] for r in summary["runs"]], ["ok", "failed", "skipped"]
            )
            self.assertEqual([g["question"] for g in summary["groups"]], ["startup"])
            self.assertEqual(summary["finished"], summary["planned"])

    def test_only_quick_measurements_continue_after_a_failed_case(self):
        agent = "omp"
        for continues in (True, False):
            cases = [
                {"id": name, "agent": agent, "question": name}
                for name in ("first", "next")
            ]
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
                        bench.run(
                            out, [agent], images, smoke=False, commit=None, full=True
                        )
                self.assertEqual(execute.call_count, 2 if continues else 1)
