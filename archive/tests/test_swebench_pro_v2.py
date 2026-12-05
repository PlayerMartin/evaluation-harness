import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from evalharness.benchmarks import get_benchmark
from evalharness.benchmarks import swebench_pro_v2 as sbp
from evalharness.harbor import harbor_executable
from evalharness.tasks import TaskError, captured_patch, prepare

SHA = "0" * 40
TASKS = [
    f"instance_NodeBB__NodeBB-{SHA}-vnan",
    f"instance_element-hq__element-web-{'1' * 40}-vnan",
    f"instance_gravitational__teleport-{'2' * 40}",
]

# The shape of upstream's task.toml (v2/tasks at the pinned commit).
TASK_TOML = """schema_version = "1.4"
artifacts = []

[task]
name = "swebench-pro/{task}"
version = "1.0.0"

[metadata]
category = "debugging"

[verifier]
network_mode = "public"
timeout_sec = 3000.0
collect = []

[verifier.env]

[agent]
network_mode = "no-network"
timeout_sec = 3000.0

[environment]
network_mode = "public"
docker_image = "ghcr.io/scaleapi/swe-bench_pro-v2:{task}"
cpus = 1

[environment.env]

[solution.env]
"""


def fake_checkout(url, commit, dest, sparse=None):
    shutil.rmtree(dest, ignore_errors=True)
    for task in TASKS:
        task_dir = dest / "v2" / "tasks" / task
        for sub in ("solution", "tests", "environment"):
            (task_dir / sub).mkdir(parents=True)
        (task_dir / "task.toml").write_text(TASK_TOML.format(task=task))
        (task_dir / "instruction.md").write_text("fix it")
        (task_dir / "solution" / "solve.sh").write_text("#!/bin/bash\n")
        (task_dir / "tests" / "test.sh").write_text("#!/bin/bash\necho upstream\n")
        (task_dir / "environment" / "Dockerfile").write_text(f"FROM ghcr.io/scaleapi/swe-bench_pro-v2:{task}\n")
    (dest / "v2" / "hard51_ids.txt").write_text(TASKS[2] + "\n")


@pytest.fixture
def bench(monkeypatch):
    monkeypatch.setattr(sbp, "git_checkout", fake_checkout)
    from dataclasses import replace

    return replace(sbp.BENCHMARK, expected_tasks=3, expected_tags={"hard51": 1})


def test_registered():
    bench = get_benchmark("swebench-pro-v2")
    assert bench.pin == sbp.COMMIT[:12] and bench.expected_tasks == 642 and bench.expected_tags == {"hard51": 51}


def test_prepare_groups_by_repo_and_tags_hard51(tmp_path, bench):
    infos = {i.name: i for i in prepare(bench, tmp_path, log=lambda _: None)}
    assert infos[TASKS[0]].group == "NodeBB/NodeBB"
    assert infos[TASKS[2]].tags == ["hard51"] and infos[TASKS[0]].tags == []
    assert infos[TASKS[0]].agent_network == "no-network"
    assert infos[TASKS[0]].images == [f"ghcr.io/scaleapi/swe-bench_pro-v2:{TASKS[0]}"]


def test_transform_grades_in_a_fresh_container(tmp_path, bench):
    task = next(i for i in prepare(bench, tmp_path, log=lambda _: None) if i.name == TASKS[0]).path
    text = (task / "task.toml").read_text()
    config = tomllib.loads(text)
    assert config["verifier"]["environment_mode"] == "separate"
    (hook,) = config["verifier"]["collect"]
    assert "/logs/artifacts/model.patch" in hook["command"] and "/app /testbed" in hook["command"]
    # Everything else is upstream's, unchanged.
    original = tomllib.loads(TASK_TOML.format(task=TASKS[0]))
    for key in ("task", "agent", "environment", "metadata", "solution"):
        assert config[key] == original[key]
    assert (task / "tests" / "upstream_test.sh").read_text() == "#!/bin/bash\necho upstream\n"
    wrapper = (task / "tests" / "test.sh").read_text()
    assert 'git apply --verbose "$PATCH"' in wrapper and wrapper.endswith("exec bash /tests/upstream_test.sh\n")


def test_transform_refuses_an_unexpected_verifier_table(tmp_path):
    for sub in ("tests",):
        (tmp_path / sub).mkdir()
    (tmp_path / "tests" / "test.sh").write_text("")
    (tmp_path / "task.toml").write_text('[verifier]\ncollect = [{command = "x"}]\n')
    with pytest.raises(TaskError, match="unexpected"):
        sbp.fresh_container_grading(tmp_path)


def test_transformed_task_passes_harbor_lint(tmp_path, bench):
    task = prepare(bench, tmp_path, log=lambda _: None)[0].path
    result = subprocess.run([harbor_executable(), "lint", str(task)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_score_reports_reward_and_patch_size(tmp_path):
    patch = captured_patch(tmp_path)
    patch.parent.mkdir(parents=True)
    patch.write_text("diff --git a/x b/x\n")
    trial = {"trial_dir": str(tmp_path), "rewards": {"reward": 1.0}}
    assert sbp.score(trial, None) == {"reward": 1.0, "patch_bytes": 19.0}
    assert sbp.score({"trial_dir": str(tmp_path / "none"), "rewards": {}}, None) == {"patch_bytes": 0.0}


def test_repo_of():
    assert sbp.repo_of(TASKS[1]) == "element-hq/element-web"
    assert sbp.repo_of("weird") == "unknown"
    assert Path(sbp.TASKS_SUBDIR).parts == ("v2", "tasks")
