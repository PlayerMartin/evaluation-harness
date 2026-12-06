"""The Pi image `evalharness-pi:<version>`: Node + the pinned Pi, built by `prepare`, mounted into trials (AGENT-2)."""

import subprocess
from pathlib import Path

from evalharness import EvalHarnessError

PI_VERSION = "1.5.2"  # AGENT-1
PI_IMAGE = f"evalharness-pi:{PI_VERSION}"
BUILD_DIR = Path(__file__).with_name("pi_image")


def image_exists(docker: list[str]) -> bool:
    return docker_run([*docker, "image", "inspect", PI_IMAGE]).returncode == 0


def require_pi_image(docker: list[str]) -> str:
    """AGENT-2: `run` fails before any trial if the image doesn't exist."""
    if not image_exists(docker):
        raise EvalHarnessError(f"Docker image {PI_IMAGE} doesn't exist; run `evalharness prepare <benchmark>` first")
    return PI_IMAGE


def build_pi_image(docker: list[str]) -> str:
    """PREP-14: build the image unless it exists. Returns a one-line summary."""
    if image_exists(docker):
        return f"Pi image {PI_IMAGE} already built"
    build = [*docker, "build", "--build-arg", f"PI_VERSION={PI_VERSION}", "-t", PI_IMAGE, str(BUILD_DIR)]
    result = docker_run(build)
    if result.returncode != 0:
        output = (result.stderr or result.stdout).strip()[-2000:]
        raise EvalHarnessError(f"building Docker image {PI_IMAGE} from {BUILD_DIR} failed:\n{output}")
    return f"built Pi image {PI_IMAGE}"


def docker_run(command: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=False)
    except OSError as exc:
        raise EvalHarnessError(f"Docker command {command[0]!r} doesn't run: {exc}") from exc
