"""Tests for `prepare` (specs/01-prepare.md), run through the SWE-bench-Live adapter with fake parquet files.

Shape change (PREP-6) and wrong count (PREP-5) are tested with each adapter, e.g. test_swe_bench_live_multilang.py.
"""

from pathlib import Path

import pytest
from test_swe_bench_live_multilang import TS_IDS, hf, record, run_prepare, tree_bytes, write_parquet  # noqa: F401  (hf is a fixture)

from evalharness import EvalHarnessError
from evalharness.benchmarks.swe_bench_live_multilang import adapter
from evalharness.dataset import read_index, read_split, split_path, write_excluded, write_split
from evalharness.prepare import prepare
from evalharness.split import Split

NAME = adapter.NAME


def test_fresh(hf: Path, tmp_path: Path) -> None:  # noqa: F811
    """PREP-5, PREP-7, PREP-11: tasks/, index.jsonl, split.json; index has the expected count, sorted."""
    datasets = tmp_path / "datasets"
    run_prepare(hf, datasets)
    dataset = datasets / NAME
    ids = read_index(dataset)
    assert len(ids) == adapter.EXPECTED_TASKS and ids == sorted(ids)
    assert sorted(p.name for p in (dataset / "tasks").iterdir()) == ids
    split = read_split(dataset)
    assert sorted(split.dev + split.eval) == ids
    assert [p.name for p in datasets.iterdir()] == [NAME]  # no staging dir left behind


def test_re_prepare(hf: Path, tmp_path: Path) -> None:  # noqa: F811
    """PREP-9, PREP-10, PREP-11: prepare again -> tasks/ and index.jsonl byte-identical, split.json untouched."""
    datasets = tmp_path / "datasets"
    run_prepare(hf, datasets)
    dataset = datasets / NAME
    tasks_before = tree_bytes(dataset / "tasks")
    index_before = (dataset / "index.jsonl").read_bytes()
    split_mtime = split_path(dataset).stat().st_mtime_ns
    (dataset / "tasks" / "stale-file").write_text("left over", encoding="utf-8", newline="\n")
    run_prepare(hf, datasets)
    assert tree_bytes(dataset / "tasks") == tasks_before  # replaced completely, stale file gone
    assert (dataset / "index.jsonl").read_bytes() == index_before
    assert split_path(dataset).stat().st_mtime_ns == split_mtime


def test_windows_checkout(hf: Path, tmp_path: Path) -> None:  # noqa: F811
    """PREP-15: no task file and no index line contains CRLF."""
    datasets = tmp_path / "datasets"
    run_prepare(hf, datasets)
    crlf = [path for path, data in tree_bytes(datasets / NAME).items() if b"\r\n" in data]
    assert crlf == []


def test_protected(hf: Path, tmp_path: Path) -> None:  # noqa: F811
    """SPLIT-6: existing split.json -> prepare -> file unchanged, even if made with other parameters."""
    datasets = tmp_path / "datasets"
    run_prepare(hf, datasets)
    dataset = datasets / NAME
    ids = read_index(dataset)
    write_split(dataset, Split(dev_fraction=0.5, seed=7, dev=tuple(ids[:10]), eval=tuple(ids[10:])))
    before = split_path(dataset).read_bytes()
    run_prepare(hf, datasets)
    assert split_path(dataset).read_bytes() == before


def test_split_drift_on_prepare(hf: Path, tmp_path: Path) -> None:  # noqa: F811
    """SPLIT-7, PREP-10: split.json names a task the new index lacks -> prepare fails, old dataset untouched."""
    datasets = tmp_path / "datasets"
    run_prepare(hf, datasets)
    dataset = datasets / NAME
    split = read_split(dataset)
    write_split(dataset, Split(split.dev_fraction, split.seed, split.dev, (*split.eval, "org__gone-1")))
    index_before = (dataset / "index.jsonl").read_bytes()
    with pytest.raises(EvalHarnessError, match="org__gone-1"):
        run_prepare(hf, datasets)
    assert (dataset / "index.jsonl").read_bytes() == index_before


def test_excluded(hf: Path, tmp_path: Path) -> None:  # noqa: F811
    """PREP-5, PREP-17: the adapter builds the expected count plus 2, excluded.json names those 2 -> neither in
    tasks/ or index.jsonl, the index has the expected count."""
    extra = ["org__ts-extra-1", "org__ts-extra-2"]
    write_parquet(hf, "ts", [record(i) for i in TS_IDS + extra])
    datasets = tmp_path / "datasets"
    dataset = datasets / NAME
    dataset.mkdir(parents=True)
    write_excluded(dataset, {extra[0]: "Gold fails (ACC-6)", extra[1]: "manual"})
    run_prepare(hf, datasets)
    ids = read_index(dataset)
    assert len(ids) == adapter.EXPECTED_TASKS and not set(extra) & set(ids)
    assert sorted(p.name for p in (dataset / "tasks").iterdir()) == ids


def test_exclusion_not_counted(hf: Path, tmp_path: Path) -> None:  # noqa: F811
    """PREP-5, PREP-17: an exclusion the expected count still includes -> prepare fails with the counts."""
    datasets = tmp_path / "datasets"
    dataset = datasets / NAME
    dataset.mkdir(parents=True)
    write_excluded(dataset, {TS_IDS[0]: "manual"})
    expected = adapter.EXPECTED_TASKS
    with pytest.raises(EvalHarnessError, match=f"expected {expected} tasks, kept {expected - 1} \\(1 excluded\\)"):
        run_prepare(hf, datasets)
    assert not (dataset / "index.jsonl").exists()


def test_stale_exclusion(hf: Path, tmp_path: Path) -> None:  # noqa: F811
    """PREP-17, PREP-10: an excluded id the adapter doesn't produce -> prepare fails naming it, nothing written."""
    datasets = tmp_path / "datasets"
    datasets.mkdir()
    dataset = datasets / NAME
    dataset.mkdir()
    write_excluded(dataset, {"org__gone-1": "manual"})
    with pytest.raises(EvalHarnessError, match="org__gone-1"):
        run_prepare(hf, datasets)
    assert not (dataset / "index.jsonl").exists()


def test_unknown_benchmark(tmp_path: Path) -> None:
    """PREP-1: one adapter per benchmark; any other name fails."""
    with pytest.raises(EvalHarnessError, match="Unknown benchmark 'swe-bench-pro'"):
        prepare("swe-bench-pro", tmp_path / "datasets", ["harbor"])
