import json
import shutil
from pathlib import Path

import pytest

from evalharness import EvalHarnessError
from evalharness.benchmarks.sanity.dev_sanity import adapter
from evalharness.dataset import read_split, tasks_dir, write_index, write_split
from evalharness.prepare import prepare
from evalharness.split import Split, Task

NAME = adapter.NAME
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
    """The three sources, each holding its listed tasks in dev plus one unlisted dev and one eval task."""
    root = tmp_path / "datasets"
    for source, task_ids in adapter.TASKS.items():
        write_source(root, source, [*task_ids, OTHER_DEV], [OTHER_EVAL])
    return root


def test_fresh(datasets: Path) -> None:
    """DSN-1, DSN-2, DSN-3, DSN-5, DSN-6: the listed tasks copied byte for byte, stratum = source, all in dev."""
    summary = prepare(NAME, datasets, ["no-harbor-needed"])

    dataset = datasets / NAME
    assert summary.startswith(f"prepared {NAME}: 17 tasks (17 dev, 0 eval)")
    rows = [json.loads(line) for line in (dataset / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    expected = {(t, source) for source, task_ids in adapter.TASKS.items() for t in task_ids}
    assert {(row["id"], row["stratum"]) for row in rows} == expected
    split = read_split(dataset)
    assert (split.dev_fraction, len(split.dev), split.eval) == (1.0, 17, ())
    for source, task_ids in adapter.TASKS.items():
        for task_id in task_ids:
            for name in ("task.toml", "tests/test.sh"):
                copied = (tasks_dir(dataset) / task_id / name).read_bytes()
                assert copied == (tasks_dir(datasets / source) / task_id / name).read_bytes()
    assert not (tasks_dir(dataset) / OTHER_DEV).exists()


def test_not_in_dev(tmp_path: Path) -> None:
    """DSN-4: a listed task in its source's eval list fails, naming the task and the source."""
    root = tmp_path / "datasets"
    task = adapter.TASKS[LIVE][0]
    for source, task_ids in adapter.TASKS.items():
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
    task = adapter.TASKS[LIVE][-1]
    shutil.rmtree(tasks_dir(datasets / LIVE) / task)

    with pytest.raises(EvalHarnessError, match=task):
        prepare(NAME, datasets, ["no-harbor-needed"])
