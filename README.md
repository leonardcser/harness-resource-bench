<p align="center">
  <img src=".github/readme/logo.svg" width="56" alt="" />
</p>

<h1 align="center">harness resource bench</h1>

<p align="center">
  Benchmarking CPU, memory and disk use of coding agents.
  <br />
  <a href="https://leonardcser.github.io/harness-lab/resources/"><strong>See the results</strong></a>
</p>

Every harness uses a local mock model, at a pinned version in its own
container. The host measures the container from outside. The quick run measures
install size, cold and warm headless startup, memory at start, and TUI startup
and quit for every harness with a TUI. The independent full run measures coding
workloads for Claude Code, Codex, fx, omp, OpenCode, pi and smelt.

| Measure      | Question                                       |
| ------------ | ---------------------------------------------- |
| Startup      | How long until the agent takes a key?          |
| Memory       | How much does it hold, at start and over time? |
| CPU time     | How much work does a task cost?                |
| Session data | How much does a long session write to disk?    |
| Install size | How much does the install add?                 |

## Quick start

On a fresh Ubuntu VM with 6 CPUs or more, with
[harness lab](https://github.com/leonardcser/harness-lab), which installs the
harnesses, cloned next to this repository:

```sh
cd bench && ./setup.sh           # once; then log out and in again
uv run bench.py run               # quick checks for all harnesses
uv run bench.py run --full        # long workload for seven harnesses
uv run bench.py run omp           # quick checks for one harness
```

## Docs

- [How it works](bench/README.md): the cases, the commands and the code
- [Release a run](RELEASE.md): from a version bump to published results
- [Results](https://leonardcser.github.io/harness-lab/resources/): the numbers
  and their analysis

## License

[MIT](LICENSE)
