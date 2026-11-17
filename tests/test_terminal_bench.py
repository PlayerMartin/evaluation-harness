import shutil
from pathlib import Path

import pytest
import yaml
from test_runner import FakeHarbor, fake_runtime

from evalharness.agents.pi import CONFIGURED_PI
from evalharness.benchmark import PrepareContext
from evalharness.benchmarks import BENCHMARKS, get_benchmark
from evalharness.benchmarks import terminal_bench as plugin
from evalharness.benchmarks.terminal_bench import RELEASES, PrepareError, Release, TerminalBench
from evalharness.config import load_run_config
from evalharness.runner import execute, plan_run

DATASET = "terminal-bench/terminal-bench@9.9.9"
# name -> (category, gpus)
TASKS = {
    "build-kernel": ("Software", 0),
    "fold-protein": ("Science", 0),
    "jax-speedrun-gpu": ("ML", 1),
    "no-category": (None, 0),
}

TASK_TOML = """[task]
name = "terminal-bench/{name}"
{metadata}
[agent]
timeout_sec = 28800.0

[environment]
gpus = {gpus}
docker_image = "harborframework/terminal-bench:{name}-environment@sha256:abc"

[verifier.environment]
docker_image = "harborframework/terminal-bench:{name}-verifier@sha256:def"
"""


def fake_fetch(dest: Path, dataset: str) -> None:
    shutil.rmtree(dest, ignore_errors=True)
    for name, (category, gpus) in TASKS.items():
        task_dir = dest / "terminal-bench" / name
        task_dir.mkdir(parents=True)
        metadata = f'[metadata]\ncategory = "{category}"\n' if category else ""
        (task_dir / "task.toml").write_text(TASK_TOML.format(name=name, metadata=metadata, gpus=gpus))
        (task_dir / "instruction.md").write_text("do it")


@pytest.fixture
def fetches(monkeypatch):
    calls = []

    def fetch(dest, dataset):
        calls.append(dataset)
        fake_fetch(dest, dataset)

    monkeypatch.setattr(plugin, "fetch_tasks", fetch)
    monkeypatch.setitem(RELEASES, "test-cpu", Release(dataset=DATASET, n_tasks=3))
    return calls


def prepare(tmp_path, version="test-cpu", force=False):
    return TerminalBench().prepare(PrepareContext(version=version, cache_dir=tmp_path / "cache", force=force))


def test_registered_with_open_network_and_plain_pi():
    bench = get_benchmark("terminal-bench")
    assert bench.agent_network == "open"
    assert bench.agent_import_path == CONFIGURED_PI
    assert bench.default_version == "4.1.0-cpu" in RELEASES


def test_prepare_drops_gpu_tasks_and_groups_by_category(tmp_path, fetches):
    prepared = prepare(tmp_path)
    assert prepared.task_names == ["build-kernel", "fold-protein", "no-category"]
    assert prepared.path == tmp_path / "cache" / "src" / "terminal-bench"
    assert prepared.groups == {"build-kernel": "Software", "fold-protein": "Science", "no-category": "unknown"}


def test_prepare_downloads_once(tmp_path, fetches):
    prepare(tmp_path)
    prepare(tmp_path)
    assert fetches == [DATASET]
    prepare(tmp_path, force=True)
    assert fetches == [DATASET, DATASET]


def test_prepare_downloads_again_when_the_release_changes(tmp_path, fetches, monkeypatch):
    prepare(tmp_path)
    monkeypatch.setitem(RELEASES, "test-cpu", Release(dataset="terminal-bench/terminal-bench@9.9.10", n_tasks=3))
    prepare(tmp_path)
    assert fetches == [DATASET, "terminal-bench/terminal-bench@9.9.10"]


def test_prepare_rejects_unknown_version_and_wrong_count(tmp_path, fetches, monkeypatch):
    with pytest.raises(PrepareError, match="Unknown"):
        prepare(tmp_path, version="nope")
    monkeypatch.setitem(RELEASES, "test-cpu", Release(dataset=DATASET, n_tasks=63))
    with pytest.raises(PrepareError, match="Expected 63 CPU tasks"):
        prepare(tmp_path)


def test_task_images_are_the_agent_environment(tmp_path, fetches):
    prepared = prepare(tmp_path)
    assert TerminalBench().task_images(prepared, ["build-kernel"]) == {
        "build-kernel": "harborframework/terminal-bench:build-kernel-environment@sha256:abc"
    }


def test_fetch_failure_is_a_prepare_error(tmp_path, monkeypatch):
    monkeypatch.setattr(plugin, "harbor_executable", lambda: "false")
    with pytest.raises(PrepareError, match="harbor download"):
        plugin.fetch_tasks(tmp_path / "src", DATASET)


def test_first_run_downloads_the_dataset(tmp_path, profile_dir, fetches, monkeypatch):
    monkeypatch.setenv("TEST_API_KEY", "sk-test")
    root = tmp_path / "ws"
    fake_runtime(root, "0.85.1")
    run_yaml = tmp_path / "run.yaml"
    run_yaml.write_text(yaml.safe_dump({
        "name": "tb", "benchmark": "terminal-bench", "version": "test-cpu",
        "profile": str(profile_dir / "profile.yaml"), "split": "all", "env_file": None,
    }))
    cfg = load_run_config(run_yaml)

    plan = plan_run(cfg, root, BENCHMARKS)
    assert fetches == [DATASET]
    assert (root / ".cache" / "datasets" / "terminal-bench" / "test-cpu" / "PREPARED").read_text() == DATASET

    harbor = FakeHarbor()
    summary = execute(plan, cfg, harbor=harbor, log=lambda _: None)
    dataset = harbor.calls[0]["datasets"][0]
    assert dataset["path"] == str(plan.prepared.path)
    assert dataset["task_names"] == ["build-kernel", "fold-protein", "no-category"]
    assert summary["n_trials"] == 3

    plan_run(cfg, root, BENCHMARKS)
    assert fetches == [DATASET]  # cached
