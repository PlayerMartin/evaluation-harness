from pathlib import Path

import pytest

from evalharness import EvalHarnessError
from evalharness.dataset import check_split, read_index, read_split, split_path, write_index, write_split
from evalharness.split import DEV_FRACTION, SEED, Task, dev_count, make_split


def tasks_in_strata(sizes: dict[str, int]) -> list[Task]:
    return [Task(id=f"{stratum}-{i:03d}", stratum=stratum) for stratum, n in sizes.items() for i in range(n)]


def test_small_stratum() -> None:
    """SPLIT-1, SPLIT-2: 4 tasks -> 1 in dev (round_half_up(1.2))."""
    tasks = tasks_in_strata({"a": 4})
    split = make_split(tasks, DEV_FRACTION, SEED)
    assert len(split.dev) == 1
    assert sorted(split.dev + split.eval) == sorted(t.id for t in tasks)


def test_half_rounds_up() -> None:
    """SPLIT-2: 55 tasks -> 17 in dev (round_half_up(16.5)); exact halves also round up where floats miss them."""
    assert len(make_split(tasks_in_strata({"a": 55}), DEV_FRACTION, SEED).dev) == 17
    assert dev_count(0.29, 50) == 15  # 0.29 * 50 is 14.4999... in floats


def test_strata_are_split_separately() -> None:
    """SPLIT-2, SPLIT-3, SPLIT-5: each stratum contributes its own k; lists are sorted."""
    split = make_split(tasks_in_strata({"b": 55, "a": 4, "c": 38}), DEV_FRACTION, SEED)
    assert sum(t.startswith("a-") for t in split.dev) == 1
    assert sum(t.startswith("b-") for t in split.dev) == 17
    assert sum(t.startswith("c-") for t in split.dev) == 11
    assert list(split.dev) == sorted(split.dev) and list(split.eval) == sorted(split.eval)


def test_reproducible(tmp_path: Path) -> None:
    """SPLIT-3, SPLIT-5: same index, fraction and seed; split created, file deleted, created again -> identical."""
    tasks = tasks_in_strata({"a": 4, "b": 55, "c": 38})
    write_index(tmp_path, tasks)
    write_split(tmp_path, make_split(tasks, DEV_FRACTION, SEED))
    first = split_path(tmp_path).read_bytes()
    split_path(tmp_path).unlink()
    write_split(tmp_path, make_split(tasks, DEV_FRACTION, SEED))
    assert split_path(tmp_path).read_bytes() == first
    assert read_split(tmp_path) == make_split(tasks, DEV_FRACTION, SEED)
    assert read_index(tmp_path) == sorted(t.id for t in tasks)


def test_drift(tmp_path: Path) -> None:
    """SPLIT-7: split lists a task missing from the index -> fails naming the task (run-level test in 05)."""
    tasks = tasks_in_strata({"a": 4})
    split = make_split([*tasks, Task(id="gone-001", stratum="a")], DEV_FRACTION, SEED)
    with pytest.raises(EvalHarnessError, match="gone-001"):
        check_split(split, [t.id for t in tasks], tmp_path)
