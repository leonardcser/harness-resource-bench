#!/usr/bin/env python3
"""Resource benchmark of coding agents. Run containers only on the measurement host.

bench.py run [--full] [AGENT ...] [--recipe PATH] [--local-binary AGENT=PATH]
bench.py check [--full] [AGENT ...] [--recipe PATH] [--local-binary AGENT=PATH]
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
from images import prepare
from plan import plan, warmups, work
from report import RESULTS, quick_table, replay, report
from terminal import settings as terminal_settings
from workload import PROFILE_PATH, SEED

ROOT = Path(__file__).resolve().parent


def commit():
    """The commit of this code, if it has no changes. Else None. The images
    hold the one of harness lab, `lab_commit`."""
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


def folder(profile, subset):
    """A new folder for the profile, with the agent names for a subset."""
    name = time.strftime("%Y-%m-%d") + "-" + profile
    if subset:
        name += "-" + "-".join(subset)
    out, number = RESULTS / name, 2
    while out.exists():
        out, number = RESULTS / f"{name}-{number}", number + 1
    return out


def eligible_agents(full):
    return [name for name, spec in AGENTS.items() if not full or spec.tier == "full"]


def run(
    out,
    selected,
    images,
    smoke,
    commit,
    full=False,
    allow_unmeasured=False,
    unavailable=(),
):
    """Measure one profile in one session. Only full runs require every case.
    Skip the (agent, question) pairs in `unavailable`; return them with those
    that failed here."""
    cases = plan(selected, smoke, full=full)
    config = {
        "smoke": smoke,
        "profile": "full" if full else "quick",
        "subset": set(selected) != set(eligible_agents(full)),
        "versions": {agent: images["agents"][agent]["version"] for agent in selected},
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
    practice = warmups(selected) if full and not smoke else []
    unavailable = set(unavailable)
    for case in practice + cases:
        agent, question = case["agent"], case["question"]
        path = out / "cases" / case["id"]
        if (agent, question) in unavailable:
            # A partial sample cannot give a median. Don't repeat failed probes.
            result = {"status": "skipped", "error": "Earlier check or launch failed"}
            path.mkdir(parents=True)
            save(path / "result.json", result)
        else:
            print(f"START {case['id']}", flush=True)
            result = execute(case, path, images["agents"][agent]["image_id"], smoke)
            if not full and result["status"] != "ok":
                unavailable.add((agent, question))
                if question == "start-memory":
                    unavailable.add((agent, "start-warm"))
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
    complete = replay(out) if full else report(out)
    if not complete and not failed:
        raise RuntimeError("Validation failed; inspect summary.json")
    print(f"DONE {out} ({len(failed)} failed)", flush=True)
    return unavailable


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
            help="restrict the profile to named agents",
        )
        bench.add_argument(
            "--full",
            action="store_true",
            help="run the long coding workload instead of quick launch checks",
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
    custom = [register(args.recipe).name] if args.recipe else []
    # Where the install of a harness is, if not in harness lab.
    folders = {}
    if custom and (Path(args.recipe).parent / "install.toml").exists():
        source = Path(args.recipe).resolve().parent
        if source.name != custom[0]:
            parser.error(f"rename the folder {source} to {custom[0]}, as the recipe")
        folders[custom[0]] = source
    unknown = set(args.agents) - AGENTS.keys()
    if unknown:
        parser.error(f"unknown agents {sorted(unknown)}; known: {' '.join(AGENTS)}")
    eligible = eligible_agents(args.full)
    subset = list(dict.fromkeys([*args.agents, *custom]))
    if unsupported := set(subset) - set(eligible):
        parser.error(f"quick only: {', '.join(sorted(unsupported))}")
    selected = subset or eligible
    if not selected:
        parser.error("no agents configured for this profile")
    local = None
    if args.local_binary:
        agent, _, path = args.local_binary.partition("=")
        if agent not in selected or not path:
            parser.error("--local-binary takes AGENT=PATH for a measured agent")
        local = (agent, Path(path).resolve())
    host.check()
    with host.exclusive():
        images = prepare([folders.get(name, name) for name in selected], local)
        # A recipe outside the repository is not in the commit.
        publishable = args.command == "run" and not custom and images["lab_commit"]
        bench = {
            "selected": selected,
            "full": args.full,
            "images": images,
            "commit": commit() if publishable else None,
        }
        if args.command == "check":
            out = RESULTS / "check"
            shutil.rmtree(out, ignore_errors=True)
            run(out, smoke=True, **bench)
            return
        out = folder("full" if args.full else "quick", subset)
        print(f"RUN {out}", flush=True)
        if not bench["commit"]:
            print("No clean commit here and in harness lab: a local run", flush=True)
        failed = run(out / "smoke", smoke=True, allow_unmeasured=True, **bench)
        # A TUI that did not send the check's prompt has no startup time: its
        # probe can show on a login or setup screen. Other checks stand alone.
        unready = {(agent, q) for agent, q in failed if q == "startup"}
        run(out, smoke=False, unavailable=unready, **bench)
        if not args.full:
            config = json.loads((out / "manifest.json").read_text())["config"]
            groups = json.loads((out / "summary.json").read_text())["groups"]
            print(quick_table(config, groups))


if __name__ == "__main__":
    main()
