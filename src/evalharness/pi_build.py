"""The Pi runtime: Node + the pinned Pi in `.cache/`, built by `prepare`; the host needs no Node (AGENT-2)."""

import hashlib
import platform
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

from evalharness import EvalHarnessError

PI_VERSION = "1.5.2"  # AGENT-1
PI_PACKAGE = "@earendil-works/pi-coding-agent"
NODE_VERSION = "v22.23.5"  # AGENT-2: pinned like Pi; Pi itself needs >= 22.19.0
NODE_DIST = "https://nodejs.org/dist"
NODE_PLATFORM = "linux-x64"  # the trial containers' platform


def pi_dir(cache_root: Path) -> Path:
    return cache_root / "pi-runtime" / PI_VERSION


def is_built(cache_root: Path) -> bool:
    # A build is moved into place only once complete, so bin/pi existing means the whole build does.
    return (pi_dir(cache_root) / "bin" / "pi").is_file()


def require_pi(cache_root: Path) -> Path:
    """AGENT-2: `run` fails before any trial if Pi isn't built."""
    path = pi_dir(cache_root)
    if not is_built(cache_root):
        raise EvalHarnessError(f"Pi {PI_VERSION} isn't built in {path}; run `evalharness prepare <benchmark>` first")
    return path


def build_pi(cache_root: Path, node_dist: str = NODE_DIST) -> str:
    """Build into a staging dir, check Pi starts on the unpacked Node, then move it into place.

    Returns a one-line summary. ``node_dist`` is a parameter so tests need no network.
    """
    dest = pi_dir(cache_root)
    if is_built(cache_root):  # PREP-14
        return f"Pi {PI_VERSION} already built in {dest}"
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise EvalHarnessError("Pi must be built on Linux x86_64, the platform of the trial containers")
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = dest.with_name(f".{PI_VERSION}-building")
    shutil.rmtree(staging, ignore_errors=True)
    try:
        unpack_node(staging, node_dist)
        node = str(staging / "bin" / "node")
        npm = [node, str(staging / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js")]
        install = [*npm, "install", "-g", "--prefix", str(staging), "--ignore-scripts", f"{PI_PACKAGE}@{PI_VERSION}"]
        run(install, f"npm couldn't install {PI_PACKAGE}@{PI_VERSION}")
        pi_version = [node, str(staging / "bin" / "pi"), "--version"]  # on the unpacked Node, as in the container
        version = run(pi_version, "the installed Pi doesn't start").strip()
        if version.splitlines()[-1:] != [PI_VERSION]:
            raise EvalHarnessError(f"the installed Pi reports version {version!r}, expected {PI_VERSION}")
        shutil.rmtree(dest, ignore_errors=True)  # a dir without bin/pi, e.g. emptied by hand
        staging.rename(dest)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return f"built Pi {PI_VERSION} with Node {NODE_VERSION} in {dest}"


def unpack_node(dest: Path, node_dist: str) -> None:
    """The official Node build, checked against the release's SHASUMS256.txt, unpacked into ``dest``."""
    dest.mkdir(parents=True)
    name = f"node-{NODE_VERSION}-{NODE_PLATFORM}.tar.xz"
    base = f"{node_dist}/{NODE_VERSION}"
    try:
        with urllib.request.urlopen(f"{base}/SHASUMS256.txt", timeout=60) as response:
            sums = response.read().decode()
        archive = dest / name
        urllib.request.urlretrieve(f"{base}/{name}", archive)
    except OSError as exc:
        raise EvalHarnessError(f"can't download Node from {base}: {exc}") from exc
    expected = [line.split()[0] for line in sums.splitlines() if line.endswith(f"  {name}")]
    if [hashlib.sha256(archive.read_bytes()).hexdigest()] != expected:
        raise EvalHarnessError(f"checksum mismatch for {name}")
    top = f"node-{NODE_VERSION}-{NODE_PLATFORM}/"
    with tarfile.open(archive) as tar:
        members = []
        for member in tar.getmembers():
            if member.name.startswith(top):
                member.name = member.name.removeprefix(top)
                members.append(member)
        tar.extractall(dest, members=members, filter="data")
    archive.unlink()


def run(command: list[str], failure: str) -> str:
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise EvalHarnessError(f"{failure}: {exc}") from exc
    if result.returncode != 0:
        output = (result.stderr or result.stdout).strip()[-2000:]
        raise EvalHarnessError(f"{failure}:\n{output}")
    return result.stdout
