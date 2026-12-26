import json
from pathlib import Path

from test_dev_sanity import OTHER_DEV, OTHER_EVAL, write_source

from evalharness.benchmarks.sanity.goal_evaluator_sanity import adapter
from evalharness.dataset import read_split, tasks_dir
from evalharness.prepare import prepare


def test_fresh(tmp_path: Path) -> None:
    """GES-1, GES-2, GES-3, GES-4: the listed tasks copied byte for byte, stratum = source, all in dev."""
    for source, task_ids in adapter.TASKS.items():
        write_source(tmp_path, source, [*task_ids, OTHER_DEV], [OTHER_EVAL])

    summary = prepare(adapter.NAME, tmp_path, ["no-harbor-needed"])

    dataset = tmp_path / adapter.NAME
    assert summary.startswith(f"prepared {adapter.NAME}: 17 tasks (17 dev, 0 eval)")
    rows = [json.loads(line) for line in (dataset / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    expected = {(t, source) for source, task_ids in adapter.TASKS.items() for t in task_ids}
    assert {(row["id"], row["stratum"]) for row in rows} == expected
    assert (len(read_split(dataset).dev), read_split(dataset).eval) == (17, ())
    for source, task_ids in adapter.TASKS.items():
        for task_id in task_ids:
            for name in ("task.toml", "tests/test.sh"):
                copied = (tasks_dir(dataset) / task_id / name).read_bytes()
                assert copied == (tasks_dir(tmp_path / source) / task_id / name).read_bytes()
