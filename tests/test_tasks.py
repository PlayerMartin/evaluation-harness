import pytest
from helpers import fake_benchmark, write_task

from evalharness.tasks import (
    TaskError,
    cache_dir,
    captured_patch,
    dockerfile_base,
    patch_collect_command,
    prepare,
    select,
)


def test_prepare_indexes_once_and_force_rebuilds(tmp_path):
    calls = []
    bench = fake_benchmark(calls=calls)
    infos = prepare(bench, tmp_path, log=lambda _: None)
    assert [i.name for i in infos][:3] == ["task-00", "task-01", "task-02"]
    first = infos[1]
    assert first.group == "a" and first.tags == ["odd"] and first.images == ["img/task-01"]
    assert first.agent_network == "public"
    assert first.path == cache_dir(tmp_path, bench) / "tasks" / "task-01"
    prepare(bench, tmp_path, log=lambda _: None)
    assert len(calls) == 1
    prepare(bench, tmp_path, force=True, log=lambda _: None)
    assert len(calls) == 2


def test_cache_key_includes_pin_and_task_format(tmp_path):
    bench = fake_benchmark(task_format="7")
    assert cache_dir(tmp_path, bench).name == "fake@p1+7"


def test_incomplete_materialize_leaves_no_index(tmp_path):
    def broken(work_dir, tasks_dir):
        write_task(tasks_dir, "only-one")
        raise RuntimeError("download failed")

    bench = fake_benchmark(materialize=broken)
    with pytest.raises(RuntimeError):
        prepare(bench, tmp_path, log=lambda _: None)
    assert not (cache_dir(tmp_path, bench) / "index.jsonl").exists()


def test_task_and_tag_counts_are_checked(tmp_path):
    with pytest.raises(TaskError, match="Expected 11"):
        prepare(fake_benchmark(expected_tasks=11), tmp_path, log=lambda _: None)
    with pytest.raises(TaskError, match="tagged 'odd'"):
        prepare(fake_benchmark(expected_tags={"odd": 4}), tmp_path / "b", log=lambda _: None)


def test_network_mode_comes_from_task_toml(tmp_path):
    infos = prepare(fake_benchmark(network="no-network"), tmp_path, log=lambda _: None)
    assert {i.agent_network for i in infos} == {"no-network"}


def test_select_split_then_tag_then_sample(tmp_path):
    infos = prepare(fake_benchmark(), tmp_path, log=lambda _: None)
    dev = ["task-01", "task-02", "task-03", "task-05", "gone"]
    assert [i.name for i in select(infos, split_tasks=dev, tag=None, sample=None, seed=0)] == dev[:4]
    assert [i.name for i in select(infos, split_tasks=dev, tag="odd", sample=None, seed=0)] == [
        "task-01",
        "task-03",
        "task-05",
    ]
    assert len(select(infos, split_tasks=None, tag="all", sample=None, seed=0)) == 10
    a = select(infos, split_tasks=None, tag=None, sample=3, seed=1)
    assert a == select(infos, split_tasks=None, tag=None, sample=3, seed=1) and len(a) == 3
    with pytest.raises(TaskError, match="No tasks"):
        select(infos, split_tasks=["task-00"], tag="odd", sample=None, seed=0)


def test_select_explicit_names(tmp_path):
    infos = prepare(fake_benchmark(), tmp_path, log=lambda _: None)
    picked = select(infos, split_tasks=[], tag="odd", sample=1, seed=0, names=["task-04", "task-00"])
    assert [i.name for i in picked] == ["task-00", "task-04"]  # names ignore split, tag and sample
    with pytest.raises(TaskError, match="Unknown tasks"):
        select(infos, split_tasks=None, tag=None, sample=None, seed=0, names=["nope"])


def test_dockerfile_base(tmp_path):
    path = tmp_path / "Dockerfile"
    path.write_text("# comment\nFROM --platform=linux/amd64 ghcr.io/x/y@sha256:abc AS base\nRUN true\n")
    assert dockerfile_base(path) == "ghcr.io/x/y@sha256:abc"
    assert dockerfile_base(tmp_path / "missing") is None


def test_patch_collect_command_and_location(tmp_path):
    command = patch_collect_command("/app /testbed")
    assert "safe.directory" in command and "/logs/artifacts/model.patch.log" in command
    assert "for d in /app /testbed; do" in command
    assert captured_patch(tmp_path) == tmp_path / "artifacts" / "logs" / "artifacts" / "model.patch"
