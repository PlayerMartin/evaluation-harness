import json
import tomllib
from pathlib import Path

import pytest

from evalharness.agents.pi import PATCH_CAPTURING_PI
from evalharness.benchmark import ChunkContext, PrepareContext
from evalharness.benchmarks import get_benchmark
from evalharness.benchmarks import swe_opt as plugin
from evalharness.benchmarks.swe_opt import (
    GRADE_FILE,
    MAX_TURNS,
    RELEASES,
    PrepareError,
    Release,
    SweOpt,
    build_prompts,
    pipeline_issues,
    score,
)
from evalharness.profile import AgentProfile
from evalharness.results import collect_job, summarize


def row(scenario_id: str, repo: str = "pandas-dev/pandas") -> dict:
    return {
        "scenario_id": scenario_id,
        "repo": repo,
        "task": "Optimize Series.replace when using a large dict",
        "entry_point": "pandas.Series.replace",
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
def fetches(monkeypatch):
    calls = []

    def fetch(dest, commit, repo_url=""):
        calls.append(commit)
        dest.mkdir(parents=True, exist_ok=True)

    def export(harness, revision, dest):
        dest.write_text(json.dumps(ROWS))

    def prompts(harness, rows_path, dest):
        return {r["scenario_id"]: upstream_prompt(r) for r in json.loads(rows_path.read_text())}

    monkeypatch.setattr(plugin, "fetch_harness", fetch)
    monkeypatch.setattr(plugin, "export_rows", export)
    monkeypatch.setattr(plugin, "build_prompts", prompts)
    monkeypatch.setitem(RELEASES, "test", Release(commit="abc", revision="def", n_tasks=3))
    return calls


def prepare(tmp_path, version="test", force=False):
    return SweOpt().prepare(PrepareContext(version=version, cache_dir=tmp_path / "cache", force=force))


def test_registered_locked_with_patch_capture_and_quiet_grading():
    bench = get_benchmark("swe-opt")
    assert bench.agent_network == "locked"
    assert bench.agent_import_path == PATCH_CAPTURING_PI
    assert bench.quiet_postprocess
    assert bench.primary_metric == "improved_rate"
    assert bench.default_version in RELEASES


def test_prepare_writes_tasks_and_is_idempotent(tmp_path, fetches):
    prepared = prepare(tmp_path)
    assert prepared.task_names == ["pandas-1", "sklearn-3", "xarray-2"]
    assert prepared.groups == {"pandas-1": "pandas", "xarray-2": "xarray", "sklearn-3": "sklearn"}
    prepare(tmp_path)
    assert fetches == ["abc"]
    prepare(tmp_path, force=True)
    assert fetches == ["abc", "abc"]


def test_task_locks_the_agent_network_and_builds_from_the_pinned_image(tmp_path, fetches):
    task = prepare(tmp_path).path / "xarray-2"
    config = tomllib.loads((task / "task.toml").read_text())
    assert config["task"]["name"] == "swe-opt/xarray-2"
    assert config["agent"]["network_mode"] == "no-network"
    # A docker_image would make Harbor skip the Dockerfile, and with it the history squash.
    assert "docker_image" not in config["environment"]
    dockerfile = (task / "environment" / "Dockerfile").read_text()
    assert dockerfile.startswith("FROM ghcr.io/swe-opt/xarray-2:baseline@sha256:aaa\nWORKDIR /repos/xarray\n")
    assert "rm -rf .git" in dockerfile and "git add -A" in dockerfile
    assert json.loads((task / "tests" / "core_tests.json").read_text()) == ROWS[1]["core_tests"]
    assert "cd /repos/xarray" in (task / "tests" / "test.sh").read_text()


def test_instruction_is_upstreams_prompt_byte_for_byte(tmp_path, fetches):
    task = prepare(tmp_path).path / "xarray-2"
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

    monkeypatch.setattr(plugin, "_run", run)
    monkeypatch.setattr(plugin, "uv_executable", lambda: "uv")
    dest = tmp_path / "prompts"
    (dest / "stale").mkdir(parents=True)  # upstream refuses to write into an existing run
    prompts = build_prompts(tmp_path / "src", tmp_path / "rows.json", dest)
    assert prompts == {r["scenario_id"]: upstream_prompt(r) for r in ROWS}
    assert not (dest / "stale").exists()
    assert "swe_opt.prep.prompt.build_task_only_prompts" in calls[0]


def test_missing_prompt_fails_prepare(tmp_path, fetches, monkeypatch):
    monkeypatch.setattr(plugin, "build_prompts", lambda harness, rows, dest: {"pandas-1": "p"})
    with pytest.raises(PrepareError, match="no prompt for"):
        prepare(tmp_path)


def test_profile_must_give_the_prompts_turn_budget():
    profile = AgentProfile(name="p", model="openai/m", max_turns=MAX_TURNS)
    assert SweOpt().validate_profile(profile) == []
    for turns in (None, 150):
        errors = SweOpt().validate_profile(profile.model_copy(update={"max_turns": turns}))
        assert len(errors) == 1 and "max_turns: 50" in errors[0]


def test_wrong_task_count_and_unknown_version(tmp_path, fetches, monkeypatch):
    monkeypatch.setitem(RELEASES, "test", Release(commit="abc", revision="def", n_tasks=5))
    with pytest.raises(PrepareError, match="Expected 5"):
        prepare(tmp_path)
    with pytest.raises(PrepareError, match="Unknown swe-opt version"):
        prepare(tmp_path, version="nope")


def test_task_images_are_the_pinned_baselines(tmp_path, fetches):
    prepared = prepare(tmp_path)
    assert SweOpt().task_images(prepared, ["pandas-1"]) == {"pandas-1": "ghcr.io/swe-opt/pandas-1:baseline@sha256:aaa"}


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


def test_score_follows_the_paper():
    m = score(report())
    assert m["runtime_improved"] == 1.0 and m["runtime_factor"] == 2.0
    assert m["twmu_regressed"] == 1.0 and m["twmu_factor"] == 0.8
    assert m["peak_improved"] == 0.0 and "peak_factor" not in m
    assert m["improved_rate"] == pytest.approx(1 / 3)
    assert m["measurable"] == 1.0

    failed = score(report(status="tests_failed", tests_ok=False))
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


def make_trial(job_dir: Path, task: str, attempt: int, patch: str) -> Path:
    trial = job_dir / f"{task}__{attempt}"
    (trial / "agent").mkdir(parents=True)
    (trial / "agent" / "model.patch").write_text(patch)
    result = {
        "task_name": f"swe-opt/{task}",
        "trial_name": trial.name,
        "verifier_result": {"rewards": {"reward": 1.0}},
    }
    (trial / "result.json").write_text(json.dumps(result))
    return trial


def test_postprocess_grades_each_trial_alone_and_scores_it(tmp_path, fetches, monkeypatch):
    prepared = prepare(tmp_path)
    grader = FakeGrader({"pandas-1": report(), "xarray-2": None})
    monkeypatch.setattr(plugin, "run_grader", grader)
    monkeypatch.setattr(plugin, "uv_executable", lambda: "uv")
    run_dir = tmp_path / "runs" / "r1"
    job_dir = run_dir / "jobs" / "chunk-000"
    patch = "diff --git a/x b/x\n+1\n"
    make_trial(job_dir, "pandas-1", 0, patch)
    make_trial(job_dir, "pandas-1", 1, patch)
    make_trial(job_dir, "xarray-2", 0, patch)
    make_trial(job_dir, "sklearn-3", 0, "")
    logs: list[str] = []
    ctx = ChunkContext(run_dir=run_dir, job_dir=job_dir, prepared=prepared, env={}, harbor=None, log=logs.append)

    SweOpt().postprocess(ctx)
    # One upstream call per trial with a patch, each for a single scenario.
    assert [c[c.index("--scenario_id") + 1] for c in grader.calls] == ["pandas-1", "pandas-1", "xarray-2"]
    assert len({c[c.index("--inference_run_dir") + 1] for c in grader.calls}) == 3
    # Per-experiment output moves into the run; the shared anchors stay in the cache.
    assert (run_dir / "grading" / "pandas-1__0" / "eval").is_dir()
    assert not list((prepared.path.parent / "grading" / "evals").iterdir())
    assert (prepared.path.parent / "grading" / "anchors" / "pandas-1").is_dir()

    grade = json.loads((job_dir / "pandas-1__0" / GRADE_FILE).read_text())
    assert grade["status"] == "graded" and "workloads" not in grade["report"]
    assert grade["pipeline_issues"] == []
    # The grader's missing report is the only broken step, logged and kept with the trial.
    assert len(logs) == 1 and logs[0].startswith("warning: swe-opt xarray-2__0: run_evaluation wrote no report")
    assert json.loads((job_dir / "xarray-2__0" / GRADE_FILE).read_text())["pipeline_issues"]

    records = {r.trial_name: r for r in collect_job(job_dir, SweOpt())}
    assert records["pandas-1__0"].primary == pytest.approx(1 / 3)
    assert records["pandas-1__0"].metrics["reward_in_sandbox"] == 1.0
    assert records["xarray-2__0"].primary is None  # grader gave no report: unscored
    assert records["sklearn-3__0"].primary == 0.0  # empty patch
    assert records["sklearn-3__0"].metrics["patch_ok"] == 0.0

    assert records["xarray-2__0"].metrics["pipeline_issue"] == 1.0
    assert records["pandas-1__0"].metrics["pipeline_issue"] == 0.0

    summary = summarize(list(records.values()))
    assert summary["metric_means"]["runtime_factor"] == 2.0  # only trials with a verdict count
    assert summary["metric_means"]["runtime_improved"] == pytest.approx(2 / 3)

    SweOpt().postprocess(ctx)  # a resumed chunk doesn't grade again
    assert len(grader.calls) == 3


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
    issues = pipeline_issues(sandbox, grade, capture_log, trial_failed=trial_failed)
    assert len(issues) == len(expected)
    assert all(e in i for e, i in zip(expected, issues, strict=True))


def test_missing_patch_file_is_unscored_not_zero(tmp_path, fetches, monkeypatch):
    prepared = prepare(tmp_path)
    run_dir = tmp_path / "runs" / "r1"
    job_dir = run_dir / "jobs" / "chunk-000"
    trial = make_trial(job_dir, "pandas-1", 0, "")
    (trial / "agent" / "model.patch").unlink()
    logs: list[str] = []
    ctx = ChunkContext(run_dir=run_dir, job_dir=job_dir, prepared=prepared, env={}, harbor=None, log=logs.append)
    SweOpt().postprocess(ctx)
    assert len(logs) == 1 and "never captured" in logs[0]
    (record,) = collect_job(job_dir, SweOpt())
    assert record.primary is None
