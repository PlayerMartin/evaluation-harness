import json
import shutil
from pathlib import Path

import pytest
import yaml

from evalharness.agents.pi import CONFIGURED_PI as IMPORT_PATH
from evalharness.config import load_run_config
from evalharness.pi_runtime import NODE_VERSION, runtime_dir
from evalharness.profile import ProfileError
from evalharness.results import load_records
from evalharness.runner import RunError, execute, plan_run
from evalharness.splits import create_split, save_split


class FakeHarbor:
    """Writes Harbor-like trial results instead of running containers."""

    def __init__(self, fail_tasks: set[str] = frozenset()):
        self.calls: list[dict] = []
        self.fail_tasks = fail_tasks

    def __call__(self, config_path: Path, env: dict[str, str]) -> None:
        config = yaml.safe_load(config_path.read_text())
        self.calls.append(config)
        job_dir = Path(config["jobs_dir"]) / config["job_name"]
        for task in config["datasets"][0]["task_names"]:
            for attempt in range(config["n_attempts"]):
                trial = job_dir / f"{task}__{attempt}"
                (trial / "agent").mkdir(parents=True)
                failed = task in self.fail_tasks
                result = {
                    "task_name": task,
                    "trial_name": trial.name,
                    "verifier_result": None if failed else {"rewards": {"reward": 1.0 if attempt == 0 else 0.0}},
                    "agent_result": {"n_input_tokens": 100, "n_output_tokens": 10, "cost_usd": 0.5},  # Harbor reports it; we ignore it
                    "exception_info": {"exception_type": "EnvironmentStartError"} if failed else None,
                    "started_at": "2026-11-16T10:00:00+00:00",
                    "finished_at": "2026-11-16T10:01:30+00:00",
                }
                (trial / "result.json").write_text(json.dumps(result))


class RecordingCache:
    def __init__(self):
        self.events = []

    def prefetch(self, images):
        self.events.append(("prefetch", sorted(images)))

    def wait(self, images):
        self.events.append(("wait", sorted(images)))

    def release(self, images, keep=()):
        self.events.append(("release", sorted(images)))

    def close(self):
        pass


def write_run(tmp_path: Path, profile_dir: Path, **overrides) -> Path:
    cfg = {
        "name": "smoke",
        "benchmark": "fake",
        "profile": str(profile_dir / "profile.yaml"),
        "split": "dev",
        "repeats": 2,
        "chunk_size": 2,
        "env_file": None,
        "harbor": {"timeout_multiplier": 2.0},
    } | overrides
    path = tmp_path / "run.yaml"
    path.write_text(yaml.safe_dump(cfg))
    return path


@pytest.fixture
def ws(tmp_path, benchmarks):
    root = tmp_path / "ws"
    tasks = [f"task-{i:02d}" for i in range(10)]
    save_split(create_split("fake", "1.0", tasks, 0.4, seed=0), root / "manifests")
    fake_runtime(root, "0.85.1")
    return root


def fake_runtime(root, version):
    path = runtime_dir(root, version)
    path.mkdir(parents=True)
    (path / "runtime.json").write_text(json.dumps({"pi_version": version, "node_version": NODE_VERSION}))
    return path


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    monkeypatch.setenv("TEST_API_KEY", "sk-test")


def test_full_run(tmp_path, profile_dir, ws, benchmarks):
    cfg = load_run_config(write_run(tmp_path, profile_dir))
    plan = plan_run(cfg, ws, benchmarks)
    assert len(plan.tasks) == 4 and len(plan.chunks) == 2

    harbor, cache = FakeHarbor(), RecordingCache()
    summary = execute(plan, cfg, harbor=harbor, image_cache=cache, log=lambda _: None)

    job = harbor.calls[0]
    assert job["n_attempts"] == 2
    assert job["timeout_multiplier"] == 2.0  # run override
    runtime = runtime_dir(ws, "0.85.1").resolve()
    assert job["environment"] == {  # mount from evalharness, force_build from the benchmark
        "type": "docker", "delete": True, "force_build": False,
        "mounts": [{"type": "bind", "source": str(runtime), "target": "/opt/pi-runtime", "read_only": True}],
    }
    agent = job["agents"][0]
    assert agent["import_path"] == IMPORT_PATH
    assert agent["model_api_key_name"] == "TEST_API_KEY"
    assert "sk-test" not in json.dumps(job)  # secrets never land in configs
    assert [e["name"] for e in agent["kwargs"]["extensions"]] == [
        "plan-first", "multi", "budget"
    ]
    assert agent["env"] == {"BUDGET_USD": "2.00"}

    assert summary["n_trials"] == 8 and summary["n_ok"] == 8
    assert summary["mean_primary"] == 0.5
    assert summary["any_attempt_solved"] == 1.0
    assert "cost_usd" not in summary
    records = load_records(plan.run_dir)
    assert records[0].total_sec == 90.0
    assert not hasattr(records[0], "cost_usd")

    first, second = plan.chunks
    assert cache.events[0] == ("wait", [f"img/{t}" for t in first])
    assert cache.events[1] == ("prefetch", [f"img/{t}" for t in second])


def test_resume_skips_finished_chunks(tmp_path, profile_dir, ws, benchmarks):
    cfg = load_run_config(write_run(tmp_path, profile_dir))
    plan = plan_run(cfg, ws, benchmarks)
    execute(plan, cfg, harbor=FakeHarbor(), log=lambda _: None)

    resumed = plan_run(cfg, ws, benchmarks, resume_run_id=plan.run_id)
    harbor = FakeHarbor()
    execute(resumed, cfg, harbor=harbor, log=lambda _: None)
    assert harbor.calls == []
    assert resumed.tasks == plan.tasks


def test_infra_errors_are_not_scored(tmp_path, profile_dir, ws, benchmarks):
    cfg = load_run_config(write_run(tmp_path, profile_dir, split="all", chunk_size=None))
    plan = plan_run(cfg, ws, benchmarks)
    summary = execute(plan, cfg, harbor=FakeHarbor(fail_tasks={"task-00"}), log=lambda _: None)
    assert summary["n_error"] == 2
    assert summary["errors_by_type"] == {"EnvironmentStartError": 2}
    assert summary["mean_primary"] == 0.5


def test_subset_and_dry_run(tmp_path, profile_dir, ws, benchmarks, monkeypatch):
    monkeypatch.delenv("TEST_API_KEY")  # dry runs don't need the key
    cfg = load_run_config(write_run(tmp_path, profile_dir, split="all", subset={"size": 3, "seed": 1}))
    plan = plan_run(cfg, ws, benchmarks)
    assert len(plan.tasks) == 3
    harbor = FakeHarbor()
    summary = execute(plan, cfg, harbor=harbor, dry_run=True, log=lambda _: None)
    assert summary["status"] == "dry_run" and harbor.calls == []
    assert len(list((plan.run_dir / "configs").glob("*.yaml"))) == 2


def test_missing_api_key_fails(tmp_path, profile_dir, ws, benchmarks, monkeypatch):
    monkeypatch.delenv("TEST_API_KEY")
    cfg = load_run_config(write_run(tmp_path, profile_dir))
    with pytest.raises(RunError, match="TEST_API_KEY"):
        execute(plan_run(cfg, ws, benchmarks), cfg, harbor=FakeHarbor(), log=lambda _: None)


def test_locked_benchmark_rejects_network_extensions(tmp_path, ws, benchmarks):
    (tmp_path / "web-search").mkdir()
    (tmp_path / "web-search" / "index.ts").write_text("")
    (tmp_path / "p.yaml").write_text(
        "name: p\nmodel: openai/x\nextensions: [{source: ./web-search, needs_network: true}]\n"
    )
    cfg = load_run_config(write_run(tmp_path, tmp_path, benchmark="fake-locked", profile=str(tmp_path / "p.yaml")))
    with pytest.raises(RunError, match="needs network"):
        plan_run(cfg, ws, benchmarks)


def test_missing_extension_fails_the_run(tmp_path, profile_dir, ws, benchmarks):
    cfg = load_run_config(write_run(tmp_path, profile_dir))
    plan = plan_run(cfg, ws, benchmarks)
    shutil.rmtree(profile_dir / "extensions" / "plan-first")
    harbor = FakeHarbor()
    with pytest.raises(ProfileError, match="Extension not found: .*plan-first"):
        execute(plan, cfg, harbor=harbor, log=lambda _: None)
    assert harbor.calls == []


def test_missing_pi_runtime_fails_before_running(tmp_path, profile_dir, ws, benchmarks):
    shutil.rmtree(runtime_dir(ws, "0.85.1"))
    cfg = load_run_config(write_run(tmp_path, profile_dir))
    with pytest.raises(RunError, match="evalharness runtime build 0.85.1"):
        plan_run(cfg, ws, benchmarks)


def test_run_records_the_pi_runtime(tmp_path, profile_dir, ws, benchmarks):
    cfg = load_run_config(write_run(tmp_path, profile_dir))
    plan = plan_run(cfg, ws, benchmarks)
    execute(plan, cfg, harbor=FakeHarbor(), image_cache=RecordingCache(), log=lambda _: None)
    meta = json.loads((plan.run_dir / "run.json").read_text())
    assert meta["pi_runtime"]["pi_version"] == "0.85.1"


def test_run_ids_never_collide(tmp_path, profile_dir, ws, benchmarks, monkeypatch):
    import evalharness.runner as runner_mod

    class FrozenClock:
        @staticmethod
        def now(tz=None):
            from datetime import datetime

            return datetime(2026, 1, 1, 12, 0, 0, tzinfo=tz)

    monkeypatch.setattr(runner_mod, "datetime", FrozenClock)
    cfg = load_run_config(write_run(tmp_path, profile_dir))
    first = plan_run(cfg, ws, benchmarks)
    first.run_dir.mkdir(parents=True)
    second = plan_run(cfg, ws, benchmarks)
    assert second.run_id == first.run_id + "-2"


def test_resume_without_run_json_is_a_clear_error(tmp_path, profile_dir, ws, benchmarks):
    cfg = load_run_config(write_run(tmp_path, profile_dir))
    with pytest.raises(RunError, match="run.json not found"):
        plan_run(cfg, ws, benchmarks, resume_run_id="nope")


def test_extra_mounts_keep_the_pi_runtime(tmp_path, profile_dir, ws, benchmarks):
    extra = {"type": "bind", "source": "/data", "target": "/data", "read_only": True}
    cfg = load_run_config(write_run(tmp_path, profile_dir, harbor={"environment": {"mounts": [extra]}}))
    plan = plan_run(cfg, ws, benchmarks)
    harbor = FakeHarbor()
    execute(plan, cfg, harbor=harbor, image_cache=RecordingCache(), log=lambda _: None)
    targets = [m["target"] for m in harbor.calls[0]["environment"]["mounts"]]
    assert targets == ["/opt/pi-runtime", "/data"]


@pytest.mark.parametrize("override", [{"version": "9.9"}, {"benchmark": "fake-locked"}])
def test_resume_rejects_a_different_benchmark_or_version(tmp_path, profile_dir, ws, benchmarks, override):
    cfg = load_run_config(write_run(tmp_path, profile_dir))
    plan = plan_run(cfg, ws, benchmarks)
    execute(plan, cfg, harbor=FakeHarbor(), log=lambda _: None)

    other = load_run_config(write_run(tmp_path, profile_dir, **override))
    with pytest.raises(RunError, match="can't resume"):
        plan_run(other, ws, benchmarks, resume_run_id=plan.run_id)


def test_profile_limits_and_thinking_budget_reach_the_agent(tmp_path, profile_dir, ws, benchmarks):
    profile = profile_dir / "profile.yaml"
    extra = "context_window: 1000\nmax_tokens: 500\nthinking_budget: true\nthinking:"
    profile.write_text(profile.read_text().replace("thinking:", extra))
    cfg = load_run_config(write_run(tmp_path, profile_dir))
    harbor = FakeHarbor()
    execute(plan_run(cfg, ws, benchmarks), cfg, harbor=harbor, image_cache=RecordingCache(), log=lambda _: None)

    kwargs = harbor.calls[0]["agents"][0]["kwargs"]
    assert (kwargs["context_window"], kwargs["max_tokens"], kwargs["thinking_budget"]) == (1000, 500, True)


def test_without_profile_limits_the_agent_gets_none(tmp_path, profile_dir, ws, benchmarks):
    cfg = load_run_config(write_run(tmp_path, profile_dir))
    harbor = FakeHarbor()
    execute(plan_run(cfg, ws, benchmarks), cfg, harbor=harbor, image_cache=RecordingCache(), log=lambda _: None)
    assert not {"context_window", "max_tokens", "thinking_budget"} & harbor.calls[0]["agents"][0]["kwargs"].keys()


@pytest.mark.parametrize("quiet", [False, True])
def test_quiet_postprocess_waits_for_prefetches(tmp_path, profile_dir, ws, benchmarks, monkeypatch, quiet):
    from fake_benchmark import FakeBenchmark

    cache = RecordingCache()
    monkeypatch.setattr(FakeBenchmark, "quiet_postprocess", quiet)
    monkeypatch.setattr(FakeBenchmark, "postprocess", lambda self, ctx: cache.events.append(("postprocess",)))
    cfg = load_run_config(write_run(tmp_path, profile_dir))
    plan = plan_run(cfg, ws, benchmarks)
    execute(plan, cfg, harbor=FakeHarbor(), image_cache=cache, log=lambda _: None)
    first = cache.events[: cache.events.index(("postprocess",))]
    upcoming = sorted(f"img/{t}" for t in plan.chunks[1])
    assert (("wait", upcoming) in first) == quiet
