#!/usr/bin/env python3
"""Resource benchmark of coding agents. Run containers only on the measurement host.

bench.py run [--partial | AGENT ...] [--recipe PATH] [--local-binary AGENT=PATH]
bench.py check [--partial | AGENT ...] [--recipe PATH] [--local-binary AGENT=PATH]
bench.py transcript > transcript.json

README.md explains the commands.
"""

import argparse
import json
import shutil
import subprocess
import time
from pathlib import Path

import host
from agents import AGENTS, register
from case import MEMORY, execute, save
from images import InstallerCache, prepare
from plan import plan, warmups, work
from report import RESULTS, replay, report
from terminal import settings as terminal_settings
from workload import PROFILE_PATH, SEED

ROOT = Path(__file__).resolve().parent


def commit():
    """The commit of this code, if it has no changes. Else None."""
    git = ["git", "-C", str(ROOT)]
    status = subprocess.run(
        [*git, "status", "--porcelain", "."],
        capture_output=True,
        text=True,
        check=False,
    )
    if status.returncode or status.stdout:
        return None
    return subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()


def folder(selected):
    """A new folder for a run: `results/DATE`, or `results/DATE-AGENTS` for some
    agents."""
    name = time.strftime("%Y-%m-%d")
    tiers = {AGENTS[agent].tier for agent in selected}
    if len(tiers) == 1 and set(selected) == {
        name for name, agent in AGENTS.items() if agent.tier in tiers
    }:
        name += f"-{next(iter(tiers))}"
    elif len(selected) != len(AGENTS):
        name += "-" + "-".join(selected)
    out, number = RESULTS / name, 2
    while out.exists():
        out, number = RESULTS / f"{name}-{number}", number + 1
    return out


def build(selected, local, fetch):
    """The images of the agents, built with the frozen installers. With
    `fetch`, an installer of a new version is frozen first."""
    targets = [(agent, AGENTS[agent].version) for agent in selected]
    cache = InstallerCache(targets, fetch)
    try:
        base_id, records = prepare(targets, cache, local)
    finally:
        cache.close()
    return {"base_image_id": base_id, "agents": {r["agent"]: r for r in records}}


def run(out, selected, images, smoke, commit, allow_unmeasured=False):
    """Every case of the plan, one at a time, into `out`, which holds no run. A run
    is one session. Full measurements stop at the first failed case. Partial
    measurements finish the plan so an unavailable metric cannot hide the
    other results. `commit` is from `commit()`."""
    cases = plan(selected, smoke)
    config = {
        "smoke": smoke,
        "versions": {agent: AGENTS[agent].version for agent in selected},
        "tiers": {agent: AGENTS[agent].tier for agent in selected},
        "images": images,
        "seed": SEED,
        "cpus": host.AGENT_CPUS,
        "memory": MEMORY,
        "terminal": terminal_settings(),
        "plan": cases,
    }
    if (out / "manifest.json").exists():
        raise RuntimeError(f"{out} already holds a run")
    out.mkdir(parents=True, exist_ok=True)
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    record = {"config": config, "machine": host.machine(), "started_utc": started}
    if commit:
        record["commit"] = commit
    save(out / "manifest.json", record)
    # The workload's shape, so the run stays readable after a new fit.
    shutil.copyfile(PROFILE_PATH, out / "profile.json")
    host.stay_on_harness_core()
    failed = []
    full = [agent for agent in selected if AGENTS[agent].tier == "full"]
    for case in ([] if smoke else warmups(full)) + cases:
        print(f"START {case['id']}", flush=True)
        image_id = images["agents"][case["agent"]]["image_id"]
        path = out / "cases" / case["id"]
        result = execute(case, path, image_id, smoke)
        print(
            f"{result['status'].upper()} {case['id']} {result.get('error', '')}",
            flush=True,
        )
        report(out)
        if result["status"] != "ok":
            if not smoke and full:
                raise RuntimeError(f"Invalid sample; investigate: {path}")
            failed.append(case["id"])
    if failed and smoke and (full or not allow_unmeasured):
        raise RuntimeError(f"Setup check failed: {', '.join(failed)}")
    if not replay(out) and not failed:
        raise RuntimeError("Validation failed; inspect summary.json")
    print(f"DONE {out} ({len(failed)} failed)", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="measure agents in a new run")
    check_parser = commands.add_parser(
        "check", help="build the images and run the short setup check only"
    )
    for bench in (run_parser, check_parser):
        bench.add_argument(
            "agents",
            nargs="*",
            metavar="AGENT",
            help="measure named agents at their configured tiers",
        )
        bench.add_argument(
            "--partial",
            action="store_true",
            help="select partial agents instead of the default full agents",
        )
        bench.add_argument(
            "--recipe",
            metavar="PATH",
            help="also measure the agent of this recipe; with no AGENT, only it",
        )
        bench.add_argument(
            "--local-binary",
            metavar="AGENT=PATH",
            help="install a local build of an agent that ships as one binary",
        )
    commands.add_parser("transcript", help="print the work that the model sends")
    args = parser.parse_args(argv)
    if args.command == "transcript":
        print(json.dumps(work()))
        return
    if args.partial and (args.agents or args.recipe):
        parser.error("--partial cannot be combined with agent names or --recipe")
    custom = [register(args.recipe).name] if args.recipe else []
    unknown = set(args.agents) - AGENTS.keys()
    if unknown:
        parser.error(f"unknown agents {sorted(unknown)}; known: {' '.join(AGENTS)}")
    tier = "partial" if args.partial else "full"
    selected = list(dict.fromkeys([*args.agents, *custom])) or [
        name for name, agent in AGENTS.items() if agent.tier == tier
    ]
    if not selected:
        parser.error(f"no {tier} agents configured")
    local = None
    if args.local_binary:
        agent, _, path = args.local_binary.partition("=")
        if agent not in selected or not path:
            parser.error("--local-binary takes AGENT=PATH for a measured agent")
        local = (agent, Path(path).resolve())
    host.check()
    with host.exclusive():
        images = build(selected, local, fetch=args.command == "check")
        bench = {
            "selected": selected,
            "images": images,
            # A recipe outside the repository is not in the commit.
            "commit": commit() if args.command == "run" and not custom else None,
        }
        if args.command == "check":
            out = RESULTS / "check"
            shutil.rmtree(out, ignore_errors=True)
            run(out, smoke=True, **bench)
            return
        out = folder(selected)
        print(f"RUN {out}", flush=True)
        run(out / "smoke", smoke=True, allow_unmeasured=True, **bench)
        run(out, smoke=False, **bench)


if __name__ == "__main__":
    main()
