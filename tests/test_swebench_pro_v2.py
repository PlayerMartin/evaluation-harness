import json
import shutil
from pathlib import Path

import pytest
import yaml

from evalharness.agents.pi import PATCH_CAPTURING_PI
from evalharness.benchmark import ChunkContext, PrepareContext
from evalharness.benchmarks import get_benchmark
from evalharness.benchmarks import swebench_pro_v2 as plugin
from evalharness.benchmarks.swebench_pro_v2 import (
    RELEASES,
    PrepareError,
    Release,
    SweBenchProV2,
    build_regrade_task,
    repo_of,
)
from evalharness.results import collect_job

SHA = "0" * 40
TASKS = [
    f"instance_NodeBB__NodeBB-{SHA}-vnan",
    f"instance_element-hq__element-web-{'1' * 40}-vnan",
    f"instance_gravitational__teleport-{'2' * 40}",
]

TASK_TOML = """schema_version = "1.4"

[task]
name = "swebench-pro/{task}"
version = "1.0.0"

[agent]
network_mode = "no-network"
timeout_sec = 3000.0

[environment]
docker_image = "ghcr.io/scaleapi/swe-bench_pro-v2:{task}"
"""


def fake_fetch(dest: Path, commit: str, repo_url: str = "") -> None:
    shutil.rmtree(dest, ignore_errors=True)
    for task in TASKS:
        task_dir = dest / "v2" / "tasks" / task
        (task_dir / "solution").mkdir(parents=True)
        (task_dir / "tests").mkdir()
        (task_dir / "task.toml").write_text(TASK_TOML.format(task=task))
        (task_dir / "instruction.md").write_text("fix it")
        (task_dir / "solution" / "gold_patch.diff").write_text("gold")
        (task_dir / "tests" / "test.sh").write_text("#!/bin/bash\n")
    (dest / "v2" / "hard51_ids.txt").write_text(TASKS[2] + "\n")


@pytest.fixture
def fetches(monkeypatch):
    calls = []

    def fetch(dest, commit, repo_url=""):
        calls.append(commit)
        fake_fetch(dest, commit)

    monkeypatch.setattr(plugin, "fetch_tasks", fetch)
    monkeypatch.setitem(RELEASES, "test", Release(commit="abc", n_tasks=3))
    monkeypatch.setitem(RELEASES, "test-hard", Release(commit="abc", n_tasks=1, hard_only=True))
    return calls


def prepare(tmp_path, version="test", force=False):
    return SweBenchProV2().prepare(PrepareContext(version=version, cache_dir=tmp_path / "cache", force=force))


def test_registered_with_locked_network_and_patch_capture():
    bench = get_benchmark("swebench-pro-v2")
    assert bench.agent_network == "locked"
    assert bench.agent_import_path == PATCH_CAPTURING_PI
    assert bench.default_version in RELEASES


def test_repo_of():
    assert repo_of(TASKS[0]) == "NodeBB/NodeBB"
    assert repo_of(TASKS[1]) == "element-hq/element-web"
    assert repo_of("weird") == "unknown"


def test_prepare_is_idempotent_and_groups_by_repo(tmp_path, fetches):
    first = prepare(tmp_path)
    again = prepare(tmp_path)
    assert fetches == ["abc"]
    assert first.task_names == again.task_names == sorted(TASKS)
    assert first.path == tmp_path / "cache" / "src" / "v2" / "tasks"
    assert first.groups[TASKS[2]] == "gravitational/teleport"

    prepare(tmp_path, force=True)
    assert fetches == ["abc", "abc"]


def test_prepare_hard_subset(tmp_path, fetches):
    assert prepare(tmp_path, version="test-hard").task_names == [TASKS[2]]


def test_prepare_rejects_unknown_version_and_wrong_count(tmp_path, fetches, monkeypatch):
    with pytest.raises(PrepareError, match="Unknown"):
        prepare(tmp_path, version="9.9")
    monkeypatch.setitem(RELEASES, "test", Release(commit="abc", n_tasks=642))
    with pytest.raises(PrepareError, match="Expected 642"):
        prepare(tmp_path)


def test_task_images(tmp_path, fetches):
    prepared = prepare(tmp_path)
    images = SweBenchProV2().task_images(prepared, TASKS[:1])
    assert images == {TASKS[0]: f"ghcr.io/scaleapi/swe-bench_pro-v2:{TASKS[0]}"}


def test_build_regrade_task_swaps_solution_and_renames(tmp_path, fetches):
    prepared = prepare(tmp_path)
    patch = tmp_path / "model.patch"
    patch.write_text("diff --git a/x b/x\n")
    dest = tmp_path / "out" / "trial-1"
    build_regrade_task(prepared.path / TASKS[0], patch, dest, "trial-1")

    assert sorted(p.name for p in (dest / "solution").iterdir()) == ["model.patch", "solve.sh"]
    assert "/solution/model.patch" in (dest / "solution" / "solve.sh").read_text()
    assert 'name = "swebench-pro-regrade/trial-1"' in (dest / "task.toml").read_text()
    assert (dest / "tests" / "test.sh").exists()
    assert (prepared.path / TASKS[0] / "solution" / "gold_patch.diff").exists()  # source untouched


def write_agent_trial(job_dir: Path, task: str, trial: str, patch: str | None, reward: float = 1.0) -> Path:
    trial_dir = job_dir / trial
    (trial_dir / "agent").mkdir(parents=True)
    if patch is not None:
        (trial_dir / "agent" / "model.patch").write_text(patch)
    result = {
        "task_name": f"swebench-pro/{task}",
        "trial_name": trial,
        "verifier_result": {"rewards": {"reward": reward}},
        "agent_result": {},
    }
    (trial_dir / "result.json").write_text(json.dumps(result))
    return trial_dir


class FakeRegradeHarbor:
    """Pretends to run the oracle re-grade job: reward per trial name, missing = no result."""

    def __init__(self, rewards: dict[str, float]):
        self.rewards = rewards
        self.configs = []

    def __call__(self, config_path: Path, env: dict[str, str]) -> None:
        config = yaml.safe_load(config_path.read_text())
        self.configs.append(config)
        job_dir = Path(config["jobs_dir"]) / config["job_name"]
        tasks_dir = Path(config["datasets"][0]["path"])
        for name in config["datasets"][0]["task_names"]:
            assert (tasks_dir / name / "solution" / "model.patch").exists()
            if name not in self.rewards:
                continue
            out = job_dir / f"{name[:20]}__xyz"
            out.mkdir(parents=True)
            result = {
                "task_name": f"swebench-pro-regrade/{name}",
                "verifier_result": {"rewards": {"reward": self.rewards[name]}},
            }
            (out / "result.json").write_text(json.dumps(result))


def test_postprocess_regrades_in_fresh_sandbox(tmp_path, fetches):
    bench = SweBenchProV2()
    prepared = prepare(tmp_path)
    run_dir = tmp_path / "run"
    job_dir = run_dir / "jobs" / "chunk-000"
    passing = write_agent_trial(job_dir, TASKS[0], "t-pass", "diff\n", reward=1.0)
    tampered = write_agent_trial(job_dir, TASKS[1], "t-tampered", "diff\n", reward=1.0)
    empty = write_agent_trial(job_dir, TASKS[2], "t-empty", "", reward=0.0)
    lost = write_agent_trial(job_dir, TASKS[2], "t-lost", "diff\n", reward=0.0)

    harbor = FakeRegradeHarbor({"t-pass": 1.0, "t-tampered": 0.0})
    ctx = ChunkContext(
        run_dir=run_dir,
        job_dir=job_dir,
        prepared=prepared,
        env={"X": "1"},
        harbor=harbor,
        n_concurrent=7,
        harbor_overrides={"timeout_multiplier": 2.0, "agents": [{"name": "nope"}], "n_attempts": 3},
    )
    bench.postprocess(ctx)

    (config,) = harbor.configs
    assert config["agents"] == [{"name": "oracle"}]
    assert config["n_concurrent_trials"] == 7
    assert config["n_attempts"] == 1  # one oracle trial per patch, whatever the run's repeats
    assert config["timeout_multiplier"] == 2.0
    assert sorted(config["datasets"][0]["task_names"]) == ["t-lost", "t-pass", "t-tampered"]

    records = {r.trial_name: r for r in collect_job(job_dir, bench)}
    assert records["t-pass"].primary == 1.0
    assert records["t-tampered"].primary == 0.0
    assert records["t-tampered"].metrics["reward_in_sandbox"] == 1.0
    assert records["t-empty"].primary == 0.0
    assert records["t-lost"].primary is None  # re-grade failed: not scored, not silently 0
    assert records["t-lost"].metrics["regraded"] == 0.0
    for trial in (passing, tampered, empty, lost):
        assert (trial / "regrade.json").exists()


def test_postprocess_skips_harbor_when_no_patches(tmp_path, fetches):
    prepared = prepare(tmp_path)
    run_dir = tmp_path / "run"
    job_dir = run_dir / "jobs" / "chunk-000"
    write_agent_trial(job_dir, TASKS[0], "t-none", None, reward=0.0)
    harbor = FakeRegradeHarbor({})
    ctx = ChunkContext(
        run_dir=run_dir, job_dir=job_dir, prepared=prepared, env={}, harbor=harbor,
    )
    SweBenchProV2().postprocess(ctx)
    assert harbor.configs == []
    assert json.loads((job_dir / "t-none" / "regrade.json").read_text())["reward"] == 0.0


@pytest.mark.parametrize(
    "name_line",
    ['name = "scale/x" # upstream name', "name = 'scale/x'", 'name="scale/x"', 'name = "scale/x"   '],
)
def test_regrade_rename_keeps_the_rest_of_task_toml(tmp_path, name_line):
    src = tmp_path / "src"
    (src / "solution").mkdir(parents=True)
    (src / "task.toml").write_text(
        f'[task]\n{name_line}\ndescription = "keep me"\nauthors = "a"\n\n[agent]\ntimeout = 5\n'
    )
    (tmp_path / "p.patch").write_text("x")
    build_regrade_task(src, tmp_path / "p.patch", tmp_path / "dst", "trial1")
    text = (tmp_path / "dst" / "task.toml").read_text()
    assert 'name = "swebench-pro-regrade/trial1"' in text
    assert 'description = "keep me"' in text, f"lines were deleted:\n{text}"
    assert "[agent]" in text and "timeout = 5" in text


def test_regrade_rename_only_touches_the_task_table(tmp_path):
    src = tmp_path / "task"
    (src / "solution").mkdir(parents=True)
    (src / "task.toml").write_text(
        '[metadata]\nname = "other"\n\n[task]\nversion = "1"\nname = "orig"\n\n[agent]\nname = "x"\n'
    )
    patch = tmp_path / "model.patch"
    patch.write_text("diff")
    build_regrade_task(src, patch, tmp_path / "out", "trial-1")
    text = (tmp_path / "out" / "task.toml").read_text()
    assert 'name = "other"' in text and 'name = "x"' in text
    assert 'name = "swebench-pro-regrade/trial-1"' in text


def test_first_run_fetches_the_tasks(tmp_path, profile_dir, fetches, monkeypatch):
    from test_runner import fake_runtime

    from evalharness.benchmarks import BENCHMARKS
    from evalharness.config import load_run_config
    from evalharness.runner import plan_run

    root = tmp_path / "ws"
    fake_runtime(root, "0.85.1")
    run_yaml = tmp_path / "run.yaml"
    run_yaml.write_text(yaml.safe_dump({
        "name": "swe", "benchmark": "swebench-pro-v2", "version": "test",
        "profile": str(profile_dir / "profile.yaml"), "split": "all", "env_file": None,
    }))
    cfg = load_run_config(run_yaml)

    plan = plan_run(cfg, root, BENCHMARKS)
    assert fetches == ["abc"]
    assert plan.tasks == sorted(TASKS)
    plan_run(cfg, root, BENCHMARKS)
    assert fetches == ["abc"]  # cached
