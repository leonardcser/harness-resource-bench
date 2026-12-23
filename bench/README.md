# Benchmark

The quick profile measures startup and install costs for every harness.
The full profile measures only scripted coding workloads for recipes with
full support (smelt, pi, omp, codex, Claude Code, opencode and fx).

## One harness or a comparison

On a prepared benchmark host, use the names of the recipes in `agents/`. Only
those images are built. Omit the second name for a single run.

```sh
uv run bench.py check freehand pi
uv run bench.py run freehand pi
```

`check` builds the images and tests setup. For publication, commit the recipes
here and the installs in harness lab before `run`. For a local comparison you
can also use `uv run bench.py run pi --recipe /path/to/mine/bench.toml` after
checking it.
Quick prints a comparison when it finishes. A dash means the group was
not fully measured. See `results/ID/summary.json` for ranges and sample counts.
Selected runs, local binaries and external recipes are for local use only.

## How it works

```
 harness core, CPUs 0-1                    container, CPUs 2-5, 4 GiB
┌──────────────────┐   next tool call    ┌───────────────────────┐
│ mock model       │ ──────────────────▶ │ real agent, pinned    │
│ model/           │ ◀────────────────── │ version, TUI or       │──▶ /workspace
│ checks results   │    tool result      │ headless              │
└──────────────────┘                     └───────────────────────┘
 sampler: reads the container's cgroup every 100 ms        (measure.py)
 terminal: a tmux pane that types prompts and waits for the done marker
                                                           (terminal.py)
```

1. A local **mock model** replies like a real provider. Each reply asks for one
   tool call. The last reply of a turn prints a done marker.
2. The **agent** runs each call for real, with its own tools, in its own
   container. The model checks every result, so an agent cannot skip work.
3. The **host** measures the container from outside. It runs nothing inside.

The work comes from a seed, so every agent gets the same work. Its shape comes
from real sessions. To see it: `uv run bench.py transcript > transcript.json`.

## What it measures

| Name            | Case id        | What it measures                                                                         |
| --------------- | -------------- | ---------------------------------------------------------------------------------------- |
| Startup         | `startup`      | Time from exec until a typed key shows in the TUI, at the first and a warm launch        |
| Headless start  | `start-memory`, `start-warm` | Time from exec until the first request, cold and warm file cache          |
| Memory at start | `start-memory` | Memory (PSS) once the agent settles after its first request, headless, cold file cache   |
| Install size    | -              | Bytes added under `/root`, `/usr`, `/opt`, `/etc` and `/var/lib/dpkg`                   |
| Coding task     | `task`         | CPU and memory of a task with 24 tool calls, headless at 60 tokens/s, TUI at 30 to 1,000 |
| Long session    | `long-session` | Memory, CPU per turn and session data over 64 turns                                      |
| New sessions    | `new-sessions` | Memory over 16 sessions in one process                                                   |
| Idle            | `idle`         | CPU and memory over 5 minutes without input, after a task                                |
| Quit            | -              | Time to quit the TUI at the end of `startup`, `task` and `long-session`                  |

**Quick:** Each harness with a headless mode gets 10 cold and warm pairs, with
fresh configured homes and the same short prompt. The cold launch primes the
file cache for the warm launch. The mock holds the first request for the memory
sample. Where a TUI is available, 10 startup cases also time first launch, later
launch and quit. A failed measurement does not invalidate other checks. droid
and deepseek-harness have no TUI case: droid's needs a Factory login, and the
deepseek-harness package ships only headless and web modes. autolith has no
headless case, as no command of it runs one prompt and exits.

**Full:** Workload cases reuse a HOME from a first TUI launch and repeat 3
times. Coding TUI cases also measure the terminal's CPU time.

Results show the median and range. HOME is on disk in `/var/tmp`.

## Run it

Requirements: Linux, rootless podman, cgroup v2 with `cpu`, `cpuset`, `memory`
and `pids` delegated to the user, tmux, [uv](https://docs.astral.sh/uv/), and
CPUs 0 to 5. On a fresh Ubuntu VM, `./setup.sh` sets this up. `run` checks the
host and tells you what is missing.

The harnesses and their versions come from
[harness lab](https://github.com/leonardcser/harness-lab), which installs them
for every study. Clone it next to this repository, or set `HARNESS_LAB` to its
path.

Published runs come from [the benchmark VM](docs/vm.md). Elsewhere, use an idle
machine.

```sh
uv run bench.py run          # quick, all harnesses
uv run bench.py run --full   # manual workload, seven harnesses
uv run bench.py run omp      # quick, one harness
uv run bench.py check --full omp  # check one workload recipe
```

`run` and `check` select quick by default. `--full` requires recipes with
full support. Agent names restrict either profile.

`run` does three steps:

1. **Build:** harness lab builds one image per agent, at the version it pins,
   with the official installer frozen there.
2. **Check:** it runs a small setup check for the selected profile (`smoke/`).
   For full runs this exercises every tool kind and stops the run if a check
   fails. A quick run records setup failures and goes on, but it skips the TUI
   startup of an agent whose TUI failed the check.
3. **Measure:** it runs all cases, then replays the terminal logs.

Good to know:

- **Output:** `results/DATE-quick` or `results/DATE-full`, with names appended
  for a subset. `check` replaces `results/check`.
- **One session:** a run has no resume. A failed workload stops a full run.
  Quick skips further repeats of a failed measurement and continues with
  independent measurements. Only complete sets of repeats count.
- **Code:** if `bench/` and the installs in harness lab have no changes, `run`
  records both commits. Only such a run can be published.
- **Versions:** to update an agent, change its `install.toml` in
  [harness lab](https://github.com/leonardcser/harness-lab#install-the-harnesses).
- **Local build:** `--local-binary AGENT=PATH` installs a local build of an
  agent that ships as one binary.
- **Release:** [RELEASE.md](../RELEASE.md) gives every step, from the version
  bump to the published results.

Each run writes:

| File            | Contents                                                      | Commit? |
| --------------- | ------------------------------------------------------------- | ------- |
| `manifest.json` | Commit, versions, images, limits, plan, machine               | Yes     |
| `summary.json`  | Median, min and max per agent, question and setting           | Yes     |
| `profile.json`  | The workload profile of the run                               | Yes     |
| `cases/ID/`     | The result, the 100 ms resource timeline and the terminal log | No      |

Never commit session stores, credentials or private history.

## Add an agent

An agent is a TOML recipe in `agents/`: config files, commands and tool calls.
Harness lab installs it, from `harnesses/NAME/install.toml` there. Copy the
closest recipe, for example `agents/pi.toml`, and change it.
[`agents/agent.py`](agents/agent.py) lists the fields and placeholders, and the
loader rejects an unknown field. A Python file of the same name beside the
recipe holds what a template cannot say (`omp.py`).

To measure it without adding it to the repositories, and only it, put the recipe
and its `install.toml` in a folder with its name:

```sh
uv run bench.py check --recipe mine/bench.toml   # build, setup check
uv run bench.py run --recipe mine/bench.toml
```

Such a run records no commit, so it cannot be published.

## Reproduce a run

On a fresh Ubuntu VM with 6 CPUs or more:

```sh
git checkout COMMIT       # the "commit" in results/ID/manifest.json
git -C ../harness-lab checkout LAB_COMMIT  # its "lab_commit", if it has one
cd bench && ./setup.sh    # once; then log out and in again
uv run bench.py run       # use --full or explicit names to match the run
```

The commits hold the code, versions and installers of run ID. A run without a
`lab_commit` has them all in this repository. Your machine gives other numbers,
but the order of the agents should hold.

## Code

Each agent's recipe in `agents/` holds how to run it. The rest of the code knows
no agent.

| File                  | Role                                                      |
| --------------------- | --------------------------------------------------------- |
| `bench.py`            | The CLI, the run folder and the loop over the cases       |
| `plan.py`             | Which cases a run measures, and in what order             |
| `case.py`             | Runs one case: container, terminal, model and sampler     |
| `report.py`           | Summaries and the terminal replay                         |
| `host.py`             | Host checks, CPUs, steal time and machine info            |
| `proxmox/`            | The hook that reserves the benchmark VM's cores           |
| `agents/NAME.toml`    | Config, commands, tool calls and request texts            |
| `agents/agent.py`     | The format of a recipe, and how it becomes an agent       |
| `model/server.py`     | The mock model server and its checks                      |
| `model/requests.py`   | What a request holds: history, results, compaction        |
| `model/formats.py`    | The three API formats of the replies                      |
| `workload/`           | Generates the work from a seed and `profile.json`         |
| `workload/fit.py`     | Makes `profile.json` from smelt session stores            |
| `terminal.py`         | The tmux pane, the startup probe and the terminal replay  |
| `measure.py`          | Reads CPU, memory, disk and network from the host         |
| `images.py`           | Has harness lab build the images, measures the installs   |
| `setup.sh`            | Prepares a fresh Ubuntu VM                                |
| `container/launch.py` | In the container: marks the exec time of a launch         |
| `container/warm.py`   | In the container: an earlier session before a launch      |
| `container/evict.py`  | In the container: empties the file cache for start-memory |

Lint: `uv run ruff check .`

## Details

- [Fairness](docs/fairness.md): what keeps the comparison fair
- [The benchmark VM](docs/vm.md): the machine that publishes runs
- [Workload](docs/workload.md): the scripted work and its tool calls
- [Mock model](docs/mock-model.md): the model, its replies and the agent quirks
- [Measurement](docs/measurement.md): how each number is read from the host
