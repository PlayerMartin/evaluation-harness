"""Docker images EvalHarness builds itself and mounts into trials."""

import subprocess
from pathlib import Path

from evalharness import EvalHarnessError


def image_exists(docker: list[str], image: str) -> bool:
    return docker_run([*docker, "image", "inspect", image]).returncode == 0


def build_image(docker: list[str], image: str, build_dir: Path, build_arg: str) -> None:
    result = docker_run([*docker, "build", "--build-arg", build_arg, "-t", image, str(build_dir)])
    if result.returncode != 0:
        output = (result.stderr or result.stdout).strip()[-2000:]
        raise EvalHarnessError(f"building Docker image {image} from {build_dir} failed:\n{output}")


def docker_run(command: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    except OSError as exc:
        raise EvalHarnessError(f"Docker command {command[0]!r} doesn't run: {exc}") from exc
