"""Dev/eval splits and seeded subsets.

A split is created once per benchmark version and stored in
``manifests/<benchmark>/<version>/split.json``. Commit it; never regenerate it,
or dev-set tuning leaks into eval numbers.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

SplitName = Literal["dev", "eval", "all"]


class SplitError(RuntimeError):
    pass


@dataclass(frozen=True)
class Split:
    benchmark: str
    version: str
    seed: int
    dev_fraction: float
    dev: list[str]
    eval: list[str]
    task_set_sha: str
    created_at: str
    stratified: bool = False

    def tasks(self, which: SplitName) -> list[str]:
        if which == "dev":
            return list(self.dev)
        if which == "eval":
            return list(self.eval)
        return sorted([*self.dev, *self.eval])


def task_set_sha(task_names: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(task_names)).encode()).hexdigest()[:16]


def create_split(
    benchmark: str,
    version: str,
    task_names: list[str],
    dev_fraction: float,
    seed: int,
    groups: dict[str, str] | None = None,
) -> Split:
    if not 0 < dev_fraction < 1:
        raise SplitError("dev_fraction must be between 0 and 1")
    if len(set(task_names)) != len(task_names):
        raise SplitError("task names are not unique")

    rng = random.Random(seed)
    buckets: dict[str, list[str]] = defaultdict(list)
    for name in sorted(task_names):
        buckets[(groups or {}).get(name, "")].append(name)

    dev: list[str] = []
    for key in sorted(buckets):
        members = buckets[key]
        rng.shuffle(members)
        dev += members[: round(len(members) * dev_fraction)]
    dev_set = set(dev)
    return Split(
        benchmark=benchmark,
        version=version,
        seed=seed,
        dev_fraction=dev_fraction,
        dev=sorted(dev_set),
        eval=sorted(n for n in task_names if n not in dev_set),
        task_set_sha=task_set_sha(task_names),
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        stratified=bool(groups),
    )


def split_path(manifests_dir: Path, benchmark: str, version: str) -> Path:
    return manifests_dir / benchmark / version / "split.json"


def save_split(split: Split, manifests_dir: Path, force: bool = False) -> Path:
    path = split_path(manifests_dir, split.benchmark, split.version)
    if path.exists() and not force:
        raise SplitError(f"Split already exists: {path} (splits must stay fixed; use --force to replace)")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(split), indent=2) + "\n", encoding="utf-8")
    return path


def load_split(manifests_dir: Path, benchmark: str, version: str) -> Split:
    path = split_path(manifests_dir, benchmark, version)
    if not path.exists():
        raise SplitError(
            f"No split for {benchmark}@{version}. Create one: evalharness split create {benchmark}"
        )
    return Split(**json.loads(path.read_text(encoding="utf-8")))


def subset(task_names: list[str], size: int, seed: int) -> list[str]:
    """Deterministic random subset; the same inputs always give the same tasks."""
    pool = sorted(task_names)
    if size >= len(pool):
        return pool
    return sorted(random.Random(seed).sample(pool, size))


def check_split_matches(split: Split, task_names: list[str]) -> str | None:
    """Warn when the prepared tasks differ from the ones the split was made from."""
    if split.task_set_sha == task_set_sha(task_names):
        return None
    known = set(split.dev) | set(split.eval)
    current = set(task_names)
    return (
        f"Prepared tasks differ from the split ({len(current - known)} new, "
        f"{len(known - current)} missing). New tasks are not in any split."
    )
