import json
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest
from helpers import write_agent
from test_pool import FakeImages

from evalharness.benchmark import GradeContext
from evalharness.benchmarks import get_benchmark
from evalharness.benchmarks import swe_opt as so
from evalharness.config import load_agent
from evalharness.stages import score, summarize
from evalharness.tasks import cache_dir, captured_patch, prepare


def row(scenario_id: str, repo: str = "pandas-dev/pandas") -> dict:
    return {
        "scenario_id": scenario_id,
        "repo": repo,
        "task": "Optimize Series.replace when using a large dict",
        "core_tests": ["pandas/tests/a.py::test_x[a b]", "pandas/tests/a.py::test_y"],
        "docker": {
            "baseline": {"tag": f"ghcr.io/swe-opt/{scenario_id}:baseline", "digest": "sha256:aaa"},
            "reference": {"tag": f"ghcr.io/swe-opt/{scenario_id}:reference", "digest": "sha256:bbb"},
        },
    }


def upstream_prompt(r: dict) -> str:
    return f"BENCHMARK TASK:\r\n{r['task']}\n\nBUDGET\nYou have a maximum of 50 agent turns.\n"


ROWS = [row("pandas-1"), row("xarray-2", "pydata/xarray"), row("sklearn-3", "scikit-learn/scikit-learn")]


@pytest.fixture
def fetches():
    return []


@pytest.fixture
def bench(monkeypatch, fetches):
    calls = fetches

    def fetch(dest):
        calls.append(dest)
        dest.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(so, "fetch_harness", fetch)
    monkeypatch.setattr(so, "export_rows", lambda harness, dest: dest.write_text(json.dumps(ROWS)))
    monkeypatch.setattr(
        so,
        "build_prompts",
        lambda harness, rows_path, dest: {
            r["scenario_id"]: upstream_prompt(r) for r in json.loads(rows_path.read_text())
        },
    )
    return replace(so.BENCHMARK, expected_tasks=3)


def prepared(tmp_path, bench):
    return {i.name: i for i in prepare(bench, tmp_path, log=lambda _: None)}


def test_registered():
    bench = get_benchmark("swe-opt")
    assert bench.primary_metric == "improved_rate" and bench.grade is so.grade and bench.expected_tasks == 102


def test_prepare_writes_tasks_grouped_by_library(tmp_path, bench, fetches):
    infos = prepared(tmp_path, bench)
    assert sorted(infos) == ["pandas-1", "sklearn-3", "xarray-2"]
    assert {n: i.group for n, i in infos.items()} == {
        "pandas-1": "pandas",
        "xarray-2": "xarray",
        "sklearn-3": "sklearn",
    }
    assert infos["xarray-2"].images == ["ghcr.io/swe-opt/xarray-2:baseline@sha256:aaa"]
    prepared(tmp_path, bench)
    assert len(fetches) == 1


def test_task_locks_the_network_captures_the_patch_and_builds_from_the_pinned_image(tmp_path, bench):
    task = prepared(tmp_path, bench)["xarray-2"].path
    config = tomllib.loads((task / "task.toml").read_text())
    assert config["task"]["name"] == "swe-opt/xarray-2"
    assert config["agent"]["network_mode"] == "no-network"
    # A docker_image would make Harbor skip the Dockerfile, and with it the history squash.
    assert "docker_image" not in config["environment"]
    assert "environment_mode" not in config["verifier"]  # core tests run in the agent's container
    (hook,) = config["verifier"]["collect"]
    assert "for d in /repos/xarray;" in hook["command"]
    dockerfile = (task / "environment" / "Dockerfile").read_text()
    assert dockerfile.startswith("FROM ghcr.io/swe-opt/xarray-2:baseline@sha256:aaa\nWORKDIR /repos/xarray\n")
    assert "rm -rf .git" in dockerfile and "git add -A" in dockerfile
    assert json.loads((task / "tests" / "core_tests.json").read_text()) == ROWS[1]["core_tests"]
    assert "cd /repos/xarray" in (task / "tests" / "test.sh").read_text()


def test_instruction_is_upstreams_prompt_byte_for_byte(tmp_path, bench):
    task = prepared(tmp_path, bench)["xarray-2"].path
    assert (task / "instruction.md").read_bytes() == upstream_prompt(ROWS[1]).encode()


def test_build_prompts_maps_upstream_instance_dirs_to_scenarios(tmp_path, monkeypatch):
    calls = []

    def run(args, cwd, what):
        calls.append(args)
        out = Path(args[args.index("--out_root") + 1]) / "task_only__0123456789" / "instances"
        for r in ROWS:
            inst = out / f"{r['scenario_id']}__abcdef0123"
            inst.mkdir(parents=True)
            (inst / "row.json").write_text(json.dumps(r))
            (inst / "prompt.md").write_text(upstream_prompt(r))
        return ""

    monkeypatch.setattr(so, "_run", run)
    monkeypatch.setattr(so, "uv_executable", lambda: "uv")
    dest = tmp_path / "prompts"
    (dest / "stale").mkdir(parents=True)  # upstream refuses to write into an existing run
    prompts = so.build_prompts(tmp_path / "src", tmp_path / "rows.json", dest)
    assert prompts == {r["scenario_id"]: upstream_prompt(r) for r in ROWS}
    assert not (dest / "stale").exists()
    assert "swe_opt.prep.prompt.build_task_only_prompts" in calls[0]


def test_missing_prompt_fails_prepare(tmp_path, bench, monkeypatch):
    monkeypatch.setattr(so, "build_prompts", lambda harness, rows, dest: {"pandas-1": "p"})
    with pytest.raises(so.SweOptError, match="no prompt for"):
        prepared(tmp_path, bench)


def test_agent_must_get_the_prompts_turn_budget(tmp_path):
    path = write_agent(tmp_path)
    assert so.validate_agent(load_agent(path, {"max_turns": so.MAX_TURNS})) == []
    for turns in (None, 150):
        (error,) = so.validate_agent(load_agent(path, {"max_turns": turns}))
        assert "max_turns: 50" in error


def report(runtime="improved", peak="no_signal", twmu="regressed", status="evaluated", tests_ok=True):
    decisions = {
        "runtime_s": {"decision": runtime, "harmonic_mean_ratio_reliable": 2.0},
        "memory_peak_mib": {"decision": peak, "harmonic_mean_ratio_reliable": None},
        "memory_twmu_mib": {"decision": twmu, "harmonic_mean_ratio_reliable": 0.8},
    }
    return {
        "measurement_status": status,
        "patch_ok": True,
        "tests_ok": tests_ok,
        "metric_decisions": decisions if tests_ok else {},
        "workloads": [{"big": "table"}],
    }


def test_paper_metrics():
    m = so.paper_metrics(report())
    assert m["runtime_improved"] == 1.0 and m["runtime_factor"] == 2.0
    assert m["twmu_regressed"] == 1.0 and m["twmu_factor"] == 0.8
    assert m["peak_improved"] == 0.0 and "peak_factor" not in m
    assert m["improved_rate"] == pytest.approx(1 / 3)
    assert m["measurable"] == 1.0

    failed = so.paper_metrics(report(status="tests_failed", tests_ok=False))
    assert failed["tests_ok"] == 0.0 and failed["improved_rate"] == 0.0
    assert not any(k.endswith("_factor") for k in failed)


class FakeGrader:
    """Stands in for upstream run_evaluation: writes its report where upstream would."""

    def __init__(self, reports: dict[str, dict | None]):
        self.reports = reports
        self.calls: list[list[str]] = []

    def __call__(self, args, cwd, env, log_path):
        self.calls.append(args)
        scenario = args[args.index("--scenario_id") + 1]
        inference = Path(args[args.index("--inference_run_dir") + 1])
        results = Path(args[args.index("--results_root") + 1])
        meta = json.loads((inference / "INFERENCE_META.json").read_text())
        assert Path(meta["prompt_dataset_meta"]["dataset_path"]).is_file()
        assert (inference / "instances" / scenario / "completion.txt").read_text().startswith("diff --git")
        assert cwd.name == "src"
        (results / "anchors" / scenario).mkdir(parents=True, exist_ok=True)
        if self.reports[scenario] is not None:
            out = results / "evals" / meta["run_id"] / "instances" / scenario / "comparisons" / "baseline_vs_llm"
            out.mkdir(parents=True)
            (out / "report.json").write_text(json.dumps(self.reports[scenario]))
        return 0


def trial(run_dir: Path, task: str, attempt: int, patch: str | None, reward: float | None = 1.0) -> dict:
    trial_dir = run_dir / "trials" / f"{task}__{attempt}"
    if patch is not None:
        path = captured_patch(trial_dir)
        path.parent.mkdir(parents=True)
        path.write_text(patch)
    trial_dir.mkdir(parents=True, exist_ok=True)
    rewards = {"reward": reward} if reward is not None else {}
    return {
        "trial": trial_dir.name,
        "task": task,
        "status": "ok" if rewards else "error",
        "exception": None,
        "rewards": rewards,
        "trial_dir": str(trial_dir),
    }


@pytest.fixture
def graded_run(tmp_path, bench, monkeypatch):
    prepared(tmp_path, bench)
    grader = FakeGrader({"pandas-1": report(), "xarray-2": None})
    monkeypatch.setattr(so, "run_grader", grader)
    monkeypatch.setattr(so, "uv_executable", lambda: "uv")
    run_dir = tmp_path / "runs" / "r1"
    patch = "diff --git a/x b/x\n+1\n"
    trials = [
        trial(run_dir, "pandas-1", 0, patch),
        trial(run_dir, "pandas-1", 1, patch),
        trial(run_dir, "xarray-2", 0, patch),
        trial(run_dir, "sklearn-3", 0, ""),
    ]
    logs: list[str] = []
    images = FakeImages()
    ctx = GradeContext(run_dir=run_dir, cache_dir=cache_dir(tmp_path, bench), trials=trials, env={}, log=logs.append)
    grades = so.grade(ctx, images)
    return {"grader": grader, "grades": grades, "trials": trials, "logs": logs, "images": images, "ctx": ctx}


def test_grade_runs_each_trial_alone_with_its_images_pulled(graded_run):
    calls, ctx = graded_run["grader"].calls, graded_run["ctx"]
    # One upstream call per trial with a patch, each for a single scenario.
    assert [c[c.index("--scenario_id") + 1] for c in calls] == ["pandas-1", "pandas-1", "xarray-2"]
    assert len({c[c.index("--inference_run_dir") + 1] for c in calls}) == 3
    # Per-experiment output moves into the run; the shared anchors stay in the cache.
    assert (ctx.run_dir / "grading" / "pandas-1__0" / "eval").is_dir()
    assert not list((ctx.cache_dir / "grading" / "evals").iterdir())
    assert (ctx.cache_dir / "grading" / "anchors" / "pandas-1").is_dir()
    events = graded_run["images"].events
    pandas = ("ghcr.io/swe-opt/pandas-1:baseline@sha256:aaa", "ghcr.io/swe-opt/pandas-1:reference@sha256:bbb")
    assert events[:3] == [("wait", pandas), ("wait", pandas), ("release", pandas)]


def test_grade_rows_and_pipeline_issues(graded_run):
    grades = {g["trial"]: g for g in graded_run["grades"]}
    assert grades["pandas-1__0"]["status"] == "graded" and "workloads" not in grades["pandas-1__0"]["report"]
    assert grades["pandas-1__0"]["pipeline_issues"] == []
    assert grades["sklearn-3__0"]["status"] == "empty_patch"
    logs = graded_run["logs"]
    # The grader's missing report is the only broken step, logged and kept with the trial.
    assert len(logs) == 1 and logs[0].startswith("warning: swe-opt xarray-2__0: run_evaluation wrote no report")
    assert grades["xarray-2__0"]["pipeline_issues"]


def test_scores_follow_the_paper(graded_run):
    bench = get_benchmark("swe-opt")
    trials = graded_run["trials"]
    scores = {s["trial"]: s for s in score(trials, graded_run["grades"], bench)}
    assert scores["pandas-1__0"]["primary"] == pytest.approx(1 / 3)
    assert scores["pandas-1__0"]["metrics"]["reward_in_sandbox"] == 1.0
    assert scores["xarray-2__0"]["primary"] is None  # grader gave no report: unscored
    assert scores["sklearn-3__0"]["primary"] == 0.0  # empty patch
    assert scores["sklearn-3__0"]["metrics"]["patch_ok"] == 0.0
    assert scores["xarray-2__0"]["metrics"]["pipeline_issue"] == 1.0
    summary = summarize(trials, list(scores.values()))
    assert summary["metric_means"]["runtime_factor"] == 2.0  # only trials with a verdict count
    assert summary["metric_means"]["runtime_improved"] == pytest.approx(2 / 3)


def test_missing_patch_is_unscored_not_zero(tmp_path, bench, monkeypatch):
    prepared(tmp_path, bench)
    run_dir = tmp_path / "runs" / "r1"
    t = trial(run_dir, "pandas-1", 0, None)
    logs: list[str] = []
    ctx = GradeContext(run_dir=run_dir, cache_dir=cache_dir(tmp_path, bench), trials=[t], env={}, log=logs.append)
    (g,) = so.grade(ctx, FakeImages())
    assert g["status"] == "no_patch_file"
    assert len(logs) == 1 and "never captured" in logs[0]
    assert score([t], [g], get_benchmark("swe-opt"))[0]["primary"] is None


def graded(patch_ok=True, tests_ok=True) -> dict:
    return {"status": "graded", "patch_bytes": 9, "report": {"patch_ok": patch_ok, "tests_ok": tests_ok}}


@pytest.mark.parametrize(
    ("sandbox", "grade", "capture_log", "trial_failed", "expected"),
    [
        (1.0, graded(), "", False, []),
        (0.0, graded(tests_ok=False), "", False, []),  # the model broke the tests: both sides agree
        (1.0, {"status": "empty_patch", "patch_bytes": 0}, "", False, []),
        (0.0, {"status": "empty_patch", "patch_bytes": 0}, "", False, ["unchanged baseline"]),
        (1.0, graded(patch_ok=False), "", False, ["didn't apply in grading"]),
        (1.0, graded(tests_ok=False), "", False, ["pass in the sandbox but fail in grading"]),
        (0.0, graded(), "", False, ["fail in the sandbox but pass in grading"]),
        (None, graded(), "", False, ["left no reward"]),
        (None, graded(), "", True, []),  # a failed trial is already reported as an error
        (1.0, {"status": "no_patch_file", "patch_bytes": 0}, "", False, ["never captured"]),
        (1.0, graded(), "fatal: not a git repository", False, ["patch capture reported errors"]),
        (1.0, {"status": "unknown_task", "patch_bytes": 0}, "", False, ["isn't in the prepared rows"]),
    ],
)
def test_pipeline_issues(sandbox, grade, capture_log, trial_failed, expected):
    issues = so.pipeline_issues(sandbox, grade, capture_log, trial_failed=trial_failed)
    assert len(issues) == len(expected)
    assert all(e in i for e, i in zip(expected, issues, strict=True))
