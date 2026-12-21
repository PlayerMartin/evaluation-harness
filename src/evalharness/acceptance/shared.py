"""Shared acceptance helpers: the task file readers of every benchmark's facts (ACC-26)."""

import json
import tomllib
from pathlib import Path

from unidiff.patch import PatchSet


def read_toml(task_dir: Path) -> dict:
    return tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def task_image(task_dir: Path, toml: dict) -> str:
    """ACC-5: the `docker_image`, else the image the Dockerfile builds on (its first `FROM`)."""
    image = toml.get("environment", {}).get("docker_image")
    if image:
        return str(image)
    for line in read_text(task_dir / "environment" / "Dockerfile").splitlines():
        words = line.split()
        if words and words[0].upper() == "FROM":
            return [w for w in words[1:] if not w.startswith("--")][0]
    raise ValueError("no FROM in environment/Dockerfile")


def patch_paths(text: str) -> tuple[str, ...]:
    """The files a git diff changes; a broken diff fails to parse (ACC-28)."""
    # git quotes a path with unusual characters (e.g. non-ASCII); unidiff keeps the quotes.
    return tuple(patched.path.strip('"') for patched in PatchSet(text))
