"""The images of the agents, from harness lab, which pins and installs every
harness for all studies: `harnesses/NAME/install.toml` there. What an install
adds is measured here."""

import json
import os
import subprocess
from pathlib import Path

LAB = Path(
    os.environ.get("HARNESS_LAB", Path(__file__).resolve().parents[2] / "harness-lab")
).resolve()
# Install size is what the install adds to these directories.
INSTALL_DIRS = ("/root", "/usr", "/opt", "/etc", "/var/lib/dpkg")


def build(harnesses, local):
    """Have harness lab build an image for each of `harnesses`, a name or a
    folder with an install.toml. Return its record of what it built."""
    builder = LAB / "campaign"
    if not (builder / "images.py").exists():
        raise SystemExit(
            f"No harness-lab checkout at {LAB}. Clone it there, or set HARNESS_LAB."
        )
    command = ["uv", "run", "--project", str(builder), str(builder / "images.py")]
    if local:
        command += ["--binary", "=".join(map(str, local))]
    # This project's environment is not the lab's.
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    built = subprocess.run(
        [*command, "--json", "--", *map(str, harnesses)],
        check=True,
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    return json.loads(built.stdout)


def run(image, *command):
    return subprocess.check_output(
        ["podman", "run", "--rm", "--user", "root", image, *command], text=True
    ).strip()


def installed_bytes(image):
    output = run(image, "du", "-sk", "--total", *INSTALL_DIRS)
    return int(output.splitlines()[-1].split()[0]) * 1024


def prepare(harnesses, local=None):
    """Build the images and measure what each install added. `local` is an
    (agent, path) pair: the binary at path replaces the release of that agent."""
    built = build(harnesses, local)
    base = installed_bytes(built["base_image_id"])
    agents = {}
    for agent, record in built["images"].items():
        image = record["image_id"]
        path = run(
            image, "sh", "-c", f'readlink -f "$(command -v {record["program"]})"'
        )
        agents[agent] = record | {
            "agent": agent,
            "executable_sha256": run(image, "sha256sum", path).split()[0],
            "install_bytes": installed_bytes(image) - base,
            "install_dirs": INSTALL_DIRS,
        }
    return {
        "lab_commit": built["commit"],
        "base_image_id": built["base_image_id"],
        "agents": agents,
    }
