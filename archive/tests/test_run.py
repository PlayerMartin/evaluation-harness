import json

import pytest
import yaml
from helpers import fake_benchmark, fake_runtime, write_agent, write_result
from test_pool import FakeImages

from evalharness.config import load_run
from evalharness.run import RunError, build_env, execute, plan, write_run_files
from evalharness.splits import create_split, save_split
from evalharness.stages import read_rows
from evalharness.tasks import prepare


class FakeHarbor:
    """Stands in for `harbor trials start`: reads the layers like Harbor and writes the trial's result.json."""

    def __init__(self, rewards=lambda name: {"reward": 1.0}):
        self.calls: list[tuple[str, list]] = []
        self.rewards = rewards

    def __call__(self, task_dir, layers, log_file, env):
        merged = {}
        for layer in layers:
            merged |= yaml.safe_load(layer.read_text())
        self.calls.append((task_dir.name, merged))
        trial_dir = log_file.parents[1] / "trials" / merged["trial_name"]
        write_result(trial_dir, task_dir.name, rewards=self.rewards(merged["trial_name"]), metadata={"turns": 3})
        return 0


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    write_agent(tmp_path)
    fake_runtime(tmp_path)
    (tmp_path / "runs").mkdir()
    return tmp_path


def write_run(root, **fields):
    data = {"name": "r", "benchmark": "fake", "agent": "../agents/agent.yaml", "tasks": {"split": "all"}} | fields
    path = root / "runs" / "r.yaml"
    path.write_text(json.dumps(data))
    return path


def make_plan(root, bench=None, log=lambda _: None, **fields):
    bench = bench or fake_benchmark()
    return plan(load_run(write_run(root, **fields)), root, {"fake": bench}, log=log)


def test_plan_selects_and_writes_run_files(workspace):
    p = make_plan(workspace, filter="odd", attempts=2, harbor={"timeout_multiplier": 0.5})
    assert [t.name for t in p.tasks] == ["task-01", "task-03", "task-05", "task-07", "task-09"]
    assert len(p.jobs) == 10 and p.concurrency == 3
    write_run_files(p)
    snapshot = yaml.safe_load((p.run_dir / "config.yaml").read_text())
    assert snapshot["benchmark"] == {"name": "fake", "pin": "p1", "filter": "odd"}
    assert snapshot["agent"]["max_turns"] == 50 and snapshot["endpoint"]["name"] == "ep"
    assert (p.run_dir / "pi-agent" / "models.json").is_file()
    base = yaml.safe_load((p.run_dir / "harbor" / "base.yaml").read_text())
    assert base["agent"]["import_path"] == "evalharness.pi_agent:PiAgent"
    assert base["agent"]["extra_allowed_hosts"] == ["llm.example.org"]
    assert base["agent"]["kwargs"]["agent_dir"] == str(p.run_dir / "pi-agent")
    assert base["agent"]["kwargs"]["api_key_env"] == "TEST_API_KEY"
    assert base["environment"]["mounts"][0]["target"] == "/opt/pi-runtime"
    assert yaml.safe_load((p.run_dir / "harbor" / "user.yaml").read_text()) == {"timeout_multiplier": 0.5}
    assert len(read_rows(p.run_dir / "plan.jsonl")) == 10


def test_agent_overrides_reach_the_agent(workspace):
    p = make_plan(workspace, agent_overrides={"max_turns": 7, "thinking": "low"})
    assert p.agent.max_turns == 7 and p.agent.thinking == "low"


def test_first_run_creates_the_split_and_later_runs_reuse_it(workspace):
    logs = []
    p = make_plan(workspace, tasks={"split": "dev"}, log=logs.append)
    split = json.loads((workspace / "manifests" / "fake@p1" / "split.json").read_text())
    assert [t.name for t in p.tasks] == split["dev"] and len(split["dev"]) == 2  # 20% of 10, grouped
    assert any("commit it" in line for line in logs)
    assert [t.name for t in make_plan(workspace, tasks={"split": "eval"}).tasks] == split["eval"]


def test_split_is_used_and_default_filter_applies(workspace):
    bench = fake_benchmark(default_filter="odd")
    names = [i.name for i in prepare(bench, workspace, log=lambda _: None)]
    split = create_split("fake", "p1", names, 0.4, seed=0)
    save_split(split, workspace / "manifests")
    p = make_plan(workspace, bench, tasks={"split": "dev"})
    assert {t.name for t in p.tasks} == {n for n in split.dev if int(n[-2:]) % 2}
    assert len(make_plan(workspace, bench, tasks={"split": "dev"}, filter="all").tasks) == len(split.dev)


def test_concurrency_may_not_exceed_the_endpoint(workspace):
    with pytest.raises(RunError, match="max_concurrency 3"):
        make_plan(workspace, concurrency=4)


def test_benchmark_rules_and_network_locked_extensions(workspace):
    with pytest.raises(RunError, match="needs 1 turn"):
        make_plan(workspace, fake_benchmark(validate_agent=lambda a: ["needs 1 turn"]))
    write_agent(workspace, extensions=[{"source": "./extensions/plan-first/", "needs_network": True}])
    with pytest.raises(RunError, match="lock the agent's network"):
        make_plan(workspace, fake_benchmark(network="no-network"))


def test_execute_runs_every_trial_and_reports(workspace):
    p = make_plan(workspace, attempts=2, tasks={"names": ["task-00", "task-01"]})
    write_run_files(p)
    harbor = FakeHarbor(rewards=lambda name: {"reward": 1.0 if name.startswith("task-00") else 0.0})
    images = FakeImages()
    summary = execute(p, {}, root=workspace, trial_runner=harbor, images=images, log=lambda _: None)
    assert sorted(merged["trial_name"] for _, merged in harbor.calls) == [
        "task-00__0",
        "task-00__1",
        "task-01__0",
        "task-01__1",
    ]
    assert all(merged["trials_dir"] == str(p.run_dir / "trials") for _, merged in harbor.calls)
    assert [e for e in images.events if e[0] == "release"] == [
        ("release", ("img/task-00",)),
        ("release", ("img/task-01",)),
    ]
    assert summary["n_trials"] == 4 and summary["mean_primary"] == 0.5 and summary["any_attempt_solved"] == 0.5
    assert len(read_rows(p.run_dir / "trials.jsonl")) == 4
    assert (p.run_dir / "summary.json").is_file()


def test_grade_phase_runs_after_all_trials(workspace):
    graded = []

    def grade_fn(ctx):
        graded.append([t["trial"] for t in ctx.trials])
        return [{"trial": t["trial"], "x": 0.25} for t in ctx.trials]

    bench = fake_benchmark(grade=grade_fn, score=lambda t, g: {"reward": g["x"]} if g else {})
    p = make_plan(workspace, bench, tasks={"names": ["task-00", "task-01"]})
    write_run_files(p)
    summary = execute(p, {}, root=workspace, trial_runner=FakeHarbor(), images=FakeImages(), log=lambda _: None)
    assert graded == [["task-00__0", "task-01__0"]] and summary["mean_primary"] == 0.25
    assert len(read_rows(p.run_dir / "grades.jsonl")) == 2


def test_build_env_requires_the_api_key(tmp_path, monkeypatch):
    monkeypatch.delenv("TEST_API_KEY")
    with pytest.raises(RunError, match="TEST_API_KEY"):
        build_env(None, "TEST_API_KEY")
    (tmp_path / ".env").write_text("TEST_API_KEY=from-file\n")
    assert build_env(tmp_path / ".env", "TEST_API_KEY")["TEST_API_KEY"] == "from-file"


def test_ctrl_c_still_writes_the_rows_and_summary(workspace):
    p = make_plan(workspace, tasks={"names": ["task-00", "task-01"]}, concurrency=1)
    write_run_files(p)
    harbor = FakeHarbor()

    def interrupting(task_dir, layers, log_file, env):
        if task_dir.name == "task-01":
            raise KeyboardInterrupt
        return harbor(task_dir, layers, log_file, env)

    with pytest.raises(KeyboardInterrupt):
        execute(p, {}, root=workspace, trial_runner=interrupting, images=FakeImages(), log=lambda _: None)
    rows = {r["trial"]: r for r in read_rows(p.run_dir / "trials.jsonl")}
    assert rows["task-00__0"]["status"] == "ok" and rows["task-01__0"]["exception"] == "NoResult"
    assert json.loads((p.run_dir / "summary.json").read_text())["n_trials"] == 2
