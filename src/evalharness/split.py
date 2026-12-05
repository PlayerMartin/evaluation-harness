"""Stratified dev/eval split of a dataset's tasks."""

import random
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

DEV_FRACTION = 0.3  # SPLIT-4
SEED = 0  # SPLIT-4


@dataclass(frozen=True)
class Task:
    id: str
    stratum: str


@dataclass(frozen=True)
class Split:
    dev_fraction: float
    seed: int
    dev: tuple[str, ...]
    eval: tuple[str, ...]

    def task_ids(self, part: str) -> tuple[str, ...]:
        return self.dev if part == "dev" else self.eval


def dev_count(dev_fraction: float, n: int) -> int:
    # SPLIT-2
    exact = Decimal(str(dev_fraction)) * n
    return int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def make_split(tasks: list[Task], dev_fraction: float, seed: int) -> Split:
    strata: dict[str, list[str]] = {}
    for task in tasks:
        strata.setdefault(task.stratum, []).append(task.id)
    # SPLIT-3: one generator for all strata, strata and ids visited in sorted order.
    rng = random.Random(seed)
    dev: list[str] = []
    eval_: list[str] = []
    for stratum in sorted(strata):
        ids = sorted(strata[stratum])
        rng.shuffle(ids)
        k = dev_count(dev_fraction, len(ids))
        dev += ids[:k]
        eval_ += ids[k:]
    return Split(dev_fraction=dev_fraction, seed=seed, dev=tuple(sorted(dev)), eval=tuple(sorted(eval_)))


def split_problems(split: Split, index_ids: list[str]) -> list[str]:
    """SPLIT-7: every way split.json and index.jsonl disagree, one message per task."""
    dev, eval_, index = set(split.dev), set(split.eval), set(index_ids)
    problems = [f"task {t} is in both dev and eval" for t in sorted(dev & eval_)]
    problems += [f"task {t} is in the split but not in the index" for t in sorted((dev | eval_) - index)]
    problems += [f"task {t} is in neither dev nor eval" for t in sorted(index - dev - eval_)]
    return problems
