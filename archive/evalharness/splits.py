"""Fixed dev/eval splits over a benchmark's whole task set (benchmark@pin); filters apply after the split."""

from __future__ import annotations

import json
import math
import random
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.config import SplitName


class SplitError(EvalHarnessError):
    pass


@dataclass(frozen=True)
class Split:
    benchmark: str
    pin: str
    seed: int
    dev_fraction: float
    dev: list[str]
    eval: list[str]
    created_at: str
    stratified: bool = False

    def tasks(self, which: SplitName) -> list[str]:
        if which == "dev":
            return list(self.dev)
        if which == "eval":
            return list(self.eval)
        return sorted([*self.dev, *self.eval])


def create_split(
    benchmark: str,
    pin: str,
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

    for key in sorted(buckets):
        rng.shuffle(buckets[key])
    quotas = _dev_quotas({k: len(v) for k, v in buckets.items()}, dev_fraction, rng)
    dev_set = {name for key, members in buckets.items() for name in members[: quotas[key]]}
    if not dev_set or len(dev_set) == len(task_names):
        raise SplitError(
            f"dev_fraction {dev_fraction} gives {len(dev_set)} dev and {len(task_names) - len(dev_set)} eval tasks "
            f"out of {len(task_names)}; both must be non-empty"
        )
    return Split(
        benchmark=benchmark,
        pin=pin,
        seed=seed,
        dev_fraction=dev_fraction,
        dev=sorted(dev_set),
        eval=sorted(n for n in task_names if n not in dev_set),
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        stratified=bool(groups),
    )


def _dev_quotas(sizes: dict[str, int], fraction: float, rng: random.Random) -> dict[str, int]:
    """Dev tasks per group by largest remainder, so small groups still get their share of the total."""
    total = math.floor(sum(sizes.values()) * fraction + 0.5)
    quotas = {k: math.floor(n * fraction) for k, n in sizes.items()}
    tiebreak = {k: rng.random() for k in sorted(sizes)}
    by_remainder = sorted(sizes, key=lambda k: (-(sizes[k] * fraction - quotas[k]), tiebreak[k]))
    for key in by_remainder[: total - sum(quotas.values())]:
        quotas[key] += 1
    return quotas


def split_path(manifests_dir: Path, benchmark: str, pin: str) -> Path:
    return manifests_dir / f"{benchmark}@{pin}" / "split.json"


def save_split(split: Split, manifests_dir: Path, force: bool = False) -> Path:
    path = split_path(manifests_dir, split.benchmark, split.pin)
    if path.exists() and not force:
        raise SplitError(f"Split already exists: {path} (splits must stay fixed; use --force to replace)")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(split), indent=2) + "\n", encoding="utf-8")
    return path


def load_split(manifests_dir: Path, benchmark: str, pin: str) -> Split:
    path = split_path(manifests_dir, benchmark, pin)
    if not path.exists():
        raise SplitError(f"No split for {benchmark}@{pin}. Create one: evalharness split create {benchmark}")
    return Split(**json.loads(path.read_text(encoding="utf-8")))


def check_split_matches(split: Split, task_names: list[str]) -> str | None:
    """Warn when the prepared tasks differ from the ones the split was made from."""
    known = set(split.dev) | set(split.eval)
    current = set(task_names)
    if known == current:
        return None
    return (
        f"Prepared tasks differ from the split ({len(current - known)} new, "
        f"{len(known - current)} missing). New tasks are not in any split."
    )
