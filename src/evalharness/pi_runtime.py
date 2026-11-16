"""Node + Pi, built once on the host and bind-mounted read-only into every trial at ``/opt/pi-runtime``.

    evalharness runtime build 1.5.2

Replaces Harbor's per-trial install (nvm, Node download, ``npm install -g``): the same npm package and
flags, and a pinned Node release (``NODE_VERSION``). No fallback: a trial without a working runtime fails,
and a runtime built with a different Node is rejected.

Layout: ``glibc/`` (official Node build + Pi) and ``musl/`` (Node's musl build for e.g. Alpine images, with
Pi linked from ``glibc/``; Pi is plain JavaScript). Each trial uses the variant matching its C library,
as nvm would.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import tarfile
import urllib.request
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from harbor.agents.installed.pi import (
    _CURRENT_PI_PACKAGE,
    _LEGACY_PI_PACKAGE,
    _PI_PACKAGE_RENAME_VERSION,
)
from packaging.version import InvalidVersion, Version

from evalharness import EvalHarnessError

MOUNT_TARGET = PurePosixPath("/opt/pi-runtime")
MANIFEST = "runtime.json"
NODE_VERSION = "v22.23.5"
NODE_DIST = "https://nodejs.org/dist"
VARIANTS = {"glibc": "linux-x64", "musl": "linux-x64-musl"}


class PiRuntimeError(EvalHarnessError):
    pass


def check_version(pi_version: str) -> str:
    # The version becomes a directory name, so path characters are rejected too.
    try:
        valid = re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z.+-]*", pi_version) and Version(pi_version)
    except InvalidVersion:
        valid = False
    if not valid:
        raise PiRuntimeError(f"Invalid Pi version {pi_version!r}; use an exact version such as 1.5.2")
    return pi_version


def runtime_dir(root: Path, pi_version: str) -> Path:
    return root / ".cache" / "pi-runtime" / check_version(pi_version)


def built_runtimes(root: Path) -> list[Path]:
    return sorted(p.parent for p in (root / ".cache" / "pi-runtime").glob(f"*/{MANIFEST}"))


def require_runtime(root: Path, pi_version: str | None) -> Path:
    if not pi_version:
        raise PiRuntimeError(
            "The profile must pin pi_version (the Pi runtime is built per version)"
        )
    path = runtime_dir(root, pi_version)
    if not (path / MANIFEST).is_file():
        raise PiRuntimeError(
            f"No Pi runtime for {pi_version} at {path}. Build it with: evalharness runtime build {pi_version}"
        )
    built_with = read_manifest(path).get("node_version")
    if built_with != NODE_VERSION:
        raise PiRuntimeError(
            f"Pi runtime {pi_version} was built with Node {built_with}, but Node {NODE_VERSION} is pinned. "
            f"Rebuild it with: evalharness runtime build {pi_version} --force"
        )
    return path


def read_manifest(path: Path) -> dict[str, Any]:
    return json.loads((path / MANIFEST).read_text(encoding="utf-8"))


def mount(path: Path) -> dict[str, Any]:
    return {
        "type": "bind",
        "source": str(path.resolve()),
        "target": str(MOUNT_TARGET),
        "read_only": True,
    }


def pi_package(pi_version: str) -> str:
    version = Version(check_version(pi_version))
    return _LEGACY_PI_PACKAGE if version < _PI_PACKAGE_RENAME_VERSION else _CURRENT_PI_PACKAGE


def build_runtime(
    root: Path, pi_version: str, *, force: bool = False, log=print
) -> Path:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise PiRuntimeError(
            "The Pi runtime must be built on linux x86_64 (the trial containers' platform)"
        )
    dest = runtime_dir(root, pi_version)
    if (dest / MANIFEST).is_file() and not force:
        log(f"Pi runtime {pi_version} already built: {dest}")
        return dest

    node_version = NODE_VERSION
    package = pi_package(pi_version)
    tmp = dest.with_name(dest.name + ".building")
    shutil.rmtree(tmp, ignore_errors=True)
    glibc, musl = tmp / "glibc", tmp / "musl"
    try:
        for variant, platform_name in VARIANTS.items():
            log(f"Downloading Node {node_version} ({platform_name})")
            _install_node(node_version, platform_name, tmp / variant)

        log(f"Installing {package}@{pi_version}")
        env = {**os.environ, "PATH": f"{glibc / 'bin'}:{os.environ.get('PATH', '')}"}
        npm = [
            str(glibc / "bin" / "node"),
            str(glibc / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js"),
        ]
        _run(
            [
                *npm,
                "install",
                "-g",
                "--prefix",
                str(glibc),
                "--ignore-scripts",
                f"{package}@{pi_version}",
            ],
            env,
        )
        installed = (
            _run([str(glibc / "bin" / "pi"), "--version"], env)
            .strip()
            .splitlines()[-1]
            .strip()
        )
        if installed != pi_version:
            raise PiRuntimeError(
                f"Installed Pi reports version {installed!r}, expected {pi_version!r}"
            )

        scope = package.split("/")[0]
        (musl / "lib" / "node_modules" / scope).symlink_to(
            Path("../../../glibc/lib/node_modules", scope)
        )
        (musl / "bin" / "pi").symlink_to((glibc / "bin" / "pi").readlink())

        manifest = {
            "pi_version": pi_version,
            "pi_package": package,
            "node_version": node_version,
            "variants": list(VARIANTS),
            "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        (tmp / MANIFEST).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        shutil.rmtree(dest, ignore_errors=True)
        tmp.rename(dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    log(f"Built Pi runtime {pi_version} (Node {node_version}): {dest}")
    return dest


def _install_node(version: str, platform_name: str, dest: Path) -> None:
    dest.mkdir(parents=True)
    name = f"node-{version}-{platform_name}.tar.xz"
    with urllib.request.urlopen(
        f"{NODE_DIST}/{version}/SHASUMS256.txt", timeout=60
    ) as response:
        sums = {
            line.split()[1]: line.split()[0]
            for line in response.read().decode().splitlines()
            if line.strip()
        }
    archive = dest / name
    urllib.request.urlretrieve(f"{NODE_DIST}/{version}/{name}", archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != sums.get(name):
        raise PiRuntimeError(f"Checksum mismatch for {name}")
    top = f"node-{version}-{platform_name}/"
    with tarfile.open(archive) as tar:
        members = []
        for member in tar.getmembers():
            if member.name.startswith(top) and member.name != top:
                member.name = member.name[len(top) :]
                members.append(member)
        tar.extractall(dest, members=members, filter="data")
    archive.unlink()


def _run(cmd: list[str], env: dict[str, str]) -> str:
    result = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise PiRuntimeError(
            f"{' '.join(cmd[:3])} ... failed:\n{(result.stderr or result.stdout).strip()[-2000:]}"
        )
    return result.stdout
