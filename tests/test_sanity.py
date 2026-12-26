import json
import shutil
from pathlib import Path

import pytest

from evalharness import EvalHarnessError
from evalharness.benchmarks.sanity.datasets import SANITY_TASKS
from evalharness.dataset import read_split, tasks_dir, write_index, write_split
from evalharness.prepare import prepare
from evalharness.split import Split, Task

NAME = "dev-sanity"
LIVE = "swe-bench-live-multilang"
OTHER_DEV = "other-dev-task"
OTHER_EVAL = "other-eval-task"


def write_source(datasets: Path, source: str, dev: list[str], eval_: list[str]) -> None:
    source_dir = datasets / source
    for task_id in dev + eval_:
        task = tasks_dir(source_dir) / task_id
        (task / "tests").mkdir(parents=True)
        (task / "task.toml").write_bytes(f'[task]\nname = "{source}/{task_id}"\n'.encode())
        (task / "tests" / "test.sh").write_bytes(b"#!/bin/bash\r\necho keep these bytes\r\n")
    write_index(source_dir, [Task(id=t, stratum="typescript") for t in dev + eval_])
    write_split(source_dir, Split(dev_fraction=0.3, seed=0, dev=tuple(sorted(dev)), eval=tuple(sorted(eval_))))


@pytest.fixture
def datasets(tmp_path: Path) -> Path:
    """The three sources, each holding its dev-sanity tasks in dev plus one unlisted dev and one eval task."""
    root = tmp_path / "datasets"
    for source, task_ids in SANITY_TASKS[NAME].items():
        write_source(root, source, [*task_ids, OTHER_DEV], [OTHER_EVAL])
    return root


@pytest.mark.parametrize(
    ("name", "count"), [("dev-sanity", 17), ("goal-evaluator-sanity", 17), ("extension-sanity", 4)]
)
def test_fresh(tmp_path: Path, name: str, count: int) -> None:
    """DSN-1, DSN-2, DSN-3, DSN-5, DSN-6, GES-1..4, EXT-1..4: the listed tasks copied byte for byte, stratum = source,
    all in dev."""
    for source, task_ids in SANITY_TASKS[name].items():
        write_source(tmp_path, source, [*task_ids, OTHER_DEV], [OTHER_EVAL])

    summary = prepare(name, tmp_path, ["no-harbor-needed"])

    dataset = tmp_path / name
    assert summary.startswith(f"prepared {name}: {count} tasks ({count} dev, 0 eval)")
    rows = [json.loads(line) for line in (dataset / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    expected = {(t, source) for source, task_ids in SANITY_TASKS[name].items() for t in task_ids}
    assert {(row["id"], row["stratum"]) for row in rows} == expected
    split = read_split(dataset)
    assert (split.dev_fraction, len(split.dev), split.eval) == (1.0, count, ())
    for source, task_ids in SANITY_TASKS[name].items():
        for task_id in task_ids:
            for file in ("task.toml", "tests/test.sh"):
                copied = (tasks_dir(dataset) / task_id / file).read_bytes()
                assert copied == (tasks_dir(tmp_path / source) / task_id / file).read_bytes()
    assert not (tasks_dir(dataset) / OTHER_DEV).exists()


def test_not_in_dev(tmp_path: Path) -> None:
    """DSN-4: a listed task in its source's eval list fails, naming the task and the source."""
    root = tmp_path / "datasets"
    task = SANITY_TASKS[NAME][LIVE][0]
    for source, task_ids in SANITY_TASKS[NAME].items():
        dev = [t for t in task_ids if t != task]
        write_source(root, source, dev, [t for t in task_ids if t == task])

    with pytest.raises(EvalHarnessError, match=f"{task} is not in {LIVE}'s dev split"):
        prepare(NAME, root, ["no-harbor-needed"])
    assert not (root / NAME).exists()


def test_source_missing(datasets: Path) -> None:
    """DSN-4: an unprepared source fails, naming it."""
    shutil.rmtree(datasets / LIVE)

    with pytest.raises(EvalHarnessError, match=f"prepare {LIVE}"):
        prepare(NAME, datasets, ["no-harbor-needed"])


def test_task_dir_missing(datasets: Path) -> None:
    """DSN-4: a listed task in the index but without its task dir fails, naming it."""
    task = SANITY_TASKS[NAME][LIVE][-1]
    shutil.rmtree(tasks_dir(datasets / LIVE) / task)

    with pytest.raises(EvalHarnessError, match=task):
        prepare(NAME, datasets, ["no-harbor-needed"])
