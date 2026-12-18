"""A task as acceptance sees it, and the readers every benchmark's facts share (ACC-26)."""

import json
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AcceptanceTask:
    id: str
    benchmark: str
    dir: Path
    repo_dir: str
    repo: str
    base_commit: str
    image: str
    f2p: tuple[str, ...]
    p2p: tuple[str, ...]
    gold_patch: str
    test_patch: str
    instruction: str
    verifier_timeout_sec: float
    verifier_offline: bool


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


def verifier_timeout_sec(toml: dict) -> float:
    return float(toml["verifier"]["timeout_sec"])


def verifier_offline(toml: dict) -> bool:
    return toml["verifier"].get("network_mode") == "no-network"
