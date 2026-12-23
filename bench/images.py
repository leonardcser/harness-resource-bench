"""Freeze the official installers and build one versioned image per agent.

The scripts are served without changes. A recipe may list more files to freeze,
such as the release metadata of an installer that has no version flag.
"""

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agents import AGENTS

BASE = "harness-bench-base"
BASE_DOCKERFILE = """\
FROM docker.io/library/ubuntu:26.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \\
    curl ca-certificates bash git build-essential procps ripgrep xz-utils python3 tmux \\
    && rm -rf /var/lib/apt/lists/*
"""
# The official build of Node, for each agent that runs on it (`install.node`).
# Its size counts toward the install, and it is the same for all of them.
NODE_VERSION = "24.24.0"
NODE = f"""\
RUN cd /tmp && curl -fsSLO https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-linux-x64.tar.xz && \\
    curl -fsSL https://nodejs.org/dist/v{NODE_VERSION}/SHASUMS256.txt | grep ' node-v{NODE_VERSION}-linux-x64.tar.xz$' | sha256sum -c - && \\
    tar -xJf node-v{NODE_VERSION}-linux-x64.tar.xz -C /usr/local --strip-components=1 && \\
    rm node-v{NODE_VERSION}-linux-x64.tar.xz
"""
# Install size is what the install adds to these directories.
INSTALL_DIRS = ("/root", "/usr", "/opt", "/etc", "/var/lib/dpkg")
AGENT_DOCKERFILE = """\
FROM {base}
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
{node}{install}
RUN useradd -m -o -u 1000 bench && mkdir -p /workspace && chown bench:bench /workspace && chmod 755 /root
RUN for f in /root/.local/bin/* /root/.opencode/bin/* /root/.pi/agent/bin/*; do [ ! -e "$f" ] || ln -sf "$f" /usr/local/bin/$(basename "$f"); done
ENV HOME=/home/bench USER=bench LOGNAME=bench TERM=xterm-256color COLORTERM=truecolor
WORKDIR /workspace
USER bench
"""


def fetch_url(url):
    return subprocess.check_output(
        ["curl", "--fail", "--silent", "--show-error", "--location"]
        + ["--retry", "3", "--max-time", "120", url]
    )


def image(agent, version):
    return f"harness-bench-{agent}:{version}"


INSTALLERS = Path(__file__).resolve().parent / "installers"


class InstallerCache:
    """Serve the frozen installer scripts of `installers/` on the host
    loopback. The repository holds them, so a run of an old commit installs as
    that run did. With `fetch`, an installer that is not frozen at its version
    is downloaded; without it, that stops the run."""

    def __init__(self, targets, fetch=False):
        """`targets` lists the (agent, version) pairs that the cache serves."""
        manifest = INSTALLERS / "manifest.json"
        self.manifest = (
            json.loads(manifest.read_text()) if manifest.exists() else {"agents": {}}
        )
        frozen = self.manifest["agents"]
        for agent, version in targets:
            if frozen.get(agent, {}).get("version") != version:
                if not fetch:
                    raise ValueError(
                        f"No frozen installer for {agent} {version}: run"
                        " `uv run freeze_installers.py`, then commit installers/"
                    )
                self.freeze(agent, version)
                manifest.write_text(json.dumps(self.manifest, indent=2) + "\n")
            for name, record in frozen[agent]["files"].items():
                data = (INSTALLERS / name).read_bytes()
                if hashlib.sha256(data).hexdigest() != record["sha256"]:
                    raise ValueError(f"Installer cache integrity failure: {name}")

        class Handler(SimpleHTTPRequestHandler):
            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(Handler, directory=str(INSTALLERS))
        )
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def freeze(self, agent, version):
        """Download the installer of `agent` at `version`, in place of the one
        of an earlier version."""
        for name in self.manifest["agents"].get(agent, {}).get("files", {}):
            (INSTALLERS / name).unlink(missing_ok=True)
        files = AGENTS[agent].installer_files()
        records = {}
        for name, url in files.items():
            data = fetch_url(url)
            path = INSTALLERS / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            records[name] = {
                "url": url,
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
            }
        self.manifest["agents"][agent] = {"version": version, "files": records}

    def installer_sha256(self, agent):
        return (
            self.manifest["agents"][agent]["files"].get(agent + ".sh", {}).get("sha256")
        )

    def url(self):
        return f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def build(tag, dockerfile, binary=None):
    """Build `dockerfile` without the layer cache, so an image holds what the
    installers serve now and not what an earlier build downloaded."""
    with tempfile.TemporaryDirectory() as context:
        Path(context, "Dockerfile").write_text(dockerfile)
        if binary:
            shutil.copy(binary, Path(context, "binary"))
        subprocess.run(
            [
                "podman",
                "build",
                "--format=docker",
                "--network=host",
                "--no-cache",
                "-q",
                "-t",
                tag,
                context,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
    return image_id(tag)


def run(tag, *command):
    return subprocess.check_output(
        ["podman", "run", "--rm", "--user", "root", tag, *command], text=True
    ).strip()


def installed_bytes(tag, dirs):
    output = run(tag, "du", "-sk", "--total", *dirs)
    return int(output.splitlines()[-1].split()[0]) * 1024


def prepare(targets, cache, local=None):
    """Build an image for each (agent, version) in `targets` and record what it
    installed. `local` is an (agent, path) pair. The binary at path replaces the
    release of that agent. The images the builds replace go."""
    before = {tag: image_id(tag) for tag in [BASE, *(image(a, v) for a, v in targets)]}
    try:
        return build_all(targets, cache, local)
    finally:
        discard(before)


def image_id(tag):
    found = subprocess.run(
        ["podman", "image", "inspect", "--format", "{{.Id}}", tag],
        check=False,
        capture_output=True,
        text=True,
    )
    return found.stdout.strip() if found.returncode == 0 else None


def discard(before):
    """Remove each image a tag named in `before` and no longer names,
    children before parents. One still in use stays."""
    for tag, old in reversed(before.items()):
        if old and old != image_id(tag):
            subprocess.run(["podman", "rmi", old], check=False, capture_output=True)


def build_all(targets, cache, local):
    base_id = build(BASE, BASE_DOCKERFILE)
    base_bytes = installed_bytes(base_id, INSTALL_DIRS)
    records = []
    for agent, version in targets:
        spec = AGENTS[agent]
        binary = local[1] if local and local[0] == agent else None
        install = (
            f"COPY binary /usr/local/bin/{spec.executable}"
            if binary
            else "RUN " + spec.install_command(cache.url())
        )
        node = NODE if spec.install.get("node") and not binary else ""
        dockerfile = AGENT_DOCKERFILE.format(base=BASE, node=node, install=install)
        built_id = build(image(agent, version), dockerfile, binary)
        flag = spec.install.get("version_flag", "--version")
        reported = run(built_id, spec.executable, flag)
        if flag == "--help":
            reported = reported.partition("\n")[0]
        if not re.search(rf"(?<![\d.]){re.escape(version)}(?!\d|\.\d)", reported):
            raise RuntimeError(f"Expected {agent} {version}, got {reported}")
        path = run(
            built_id, "sh", "-c", f'readlink -f "$(command -v {spec.executable})"'
        )
        record = {
            "agent": agent,
            "version": version,
            "measured_version": reported,
            "executable_sha256": run(built_id, "sha256sum", path).split()[0],
            "install_bytes": installed_bytes(built_id, INSTALL_DIRS) - base_bytes,
            "install_dirs": INSTALL_DIRS,
            "image_id": built_id,
            "install_command": install,
            "installer_sha256": None if binary else cache.installer_sha256(agent),
            "node_version": NODE_VERSION if node else None,
            "dockerfile_sha256": hashlib.sha256(dockerfile.encode()).hexdigest(),
        }
        records.append(record)
    return base_id, records
