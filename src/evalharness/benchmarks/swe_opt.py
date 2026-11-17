"""SWE-Opt: performance optimization of pandas, xarray and scikit-learn, graded by upstream's own run_evaluation."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from evalharness import EvalHarnessError
from evalharness.agents.pi import PATCH_CAPTURING_PI, PATCH_FILE
from evalharness.benchmark import Benchmark, ChunkContext, PrepareContext, PreparedDataset
from evalharness.harbor import task_name, trial_results
from evalharness.results import TrialRecord

if TYPE_CHECKING:
    from evalharness.profile import AgentProfile

REPO_URL = "https://github.com/SWE-Opt/SWE-Opt"
DATASET = "SWE-Opt/SWE-Opt"
PREPARED_MARKER = "PREPARED"
ROWS_FILE = "rows.json"
GRADE_FILE = "swe_opt.json"

# Upstream config.yaml: repo_root is ../repos/<module> relative to /app.
LIBRARIES = {"pandas-dev/pandas": "pandas", "pydata/xarray": "xarray", "scikit-learn/scikit-learn": "sklearn"}

# Upstream analysis metric name -> our metric prefix.
METRICS = {"runtime_s": "runtime", "memory_peak_mib": "peak", "memory_twmu_mib": "twmu"}


@dataclass(frozen=True)
class Release:
    commit: str  # SWE-Opt harness commit
    revision: str  # Hugging Face dataset revision
    n_tasks: int


RELEASES: dict[str, Release] = {
    "1.0.0": Release(
        commit="48fa73e84b369d84c32290ab8d1c7ba0a800308a",
        revision="ff1fa929be31813ec2d3fa5fb67439eeddc8e5db",
        n_tasks=102,
    ),
}

# The paper's agent prompt says "You have a maximum of 50 agent turns"; the profile must give exactly that.
MAX_TURNS = 50
PROMPTS_DIR = "prompts"
# Bump when the generated task layout changes, so cached tasks are rebuilt.
TASK_FORMAT = "2"

# The image's clone has the whole upstream history and the PR's ref, so the reference fix is one `git log --all`
# away. Replace it with a single commit of the baseline tree. Files the image added without committing (e.g.
# requirements-light.txt) go into that commit, so they never show up in the agent's patch. The nearest tag stays,
# because older pandas versions compute __version__ from `git describe` at import time.
DOCKERFILE = """FROM {image}
WORKDIR {repo_dir}
RUN tag=$(git describe --tags --abbrev=0 2>/dev/null || true) \\
 && rm -rf .git \\
 && git init -q \\
 && git add -A \\
 && git -c user.name=baseline -c user.email=baseline@localhost commit -q -m baseline \\
 && if [ -n "$tag" ]; then git tag "$tag"; fi \\
 && git gc -q --prune=now
"""

TASK_TOML = """schema_version = "1.4"

[task]
name = "swe-opt/{scenario_id}"
version = "1.0.0"

[metadata]
category = "performance"
repo = "{repo}"

[agent]
network_mode = "no-network"
timeout_sec = 7200.0

[verifier]
network_mode = "no-network"
timeout_sec = 3600.0

[environment]
network_mode = "public"
build_timeout_sec = 1800.0
cpus = 4
memory_mb = 8192
storage_mb = 20480
"""

# The task's own correctness tests in the agent's container, with upstream CorrectnessRunner's pytest options.
TEST_SH = """#!/bin/bash
mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt
cd {repo_dir} || exit 1
python - <<'EOF'
import json, sys
import pytest
tests = json.load(open("/tests/core_tests.json"))
code = pytest.main([
    "--rootdir=.", "-o", "addopts=", "-o", "filterwarnings=", "-W", "ignore::DeprecationWarning",
    "--disable-warnings", "-p", "no:cacheprovider", *tests,
])
print(f"pytest exit code: {{int(code)}}")
open("/logs/verifier/reward.txt", "w").write("1" if int(code) == 0 else "0")
EOF
"""


class PrepareError(EvalHarnessError):
    pass


def uv_executable() -> str:
    found = shutil.which("uv")
    if not found:
        raise PrepareError("uv not found; SWE-Opt's grader runs in its own uv environment")
    return found


def _run(args: list[str], cwd: Path, what: str) -> str:
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise PrepareError(f"{what} failed:\n{(result.stderr or result.stdout).strip()[-4000:]}")
    return result.stdout


def fetch_harness(dest: Path, commit: str, repo_url: str = REPO_URL) -> None:
    """Shallow checkout of the SWE-Opt harness at ``commit``, with its locked environment."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for args in (
        ["init", "-q"],
        ["remote", "add", "origin", repo_url],
        ["fetch", "-q", "--depth", "1", "origin", commit],
        ["checkout", "-q", "FETCH_HEAD"],
    ):
        _run(["git", *args], dest, f"git {' '.join(args)}")
    _run([uv_executable(), "sync", "--locked", "--no-dev"], dest, "uv sync in the SWE-Opt checkout")


EXPORT_ROWS = """
import json, sys
from datasets import load_dataset
rows = load_dataset(sys.argv[1], split="test", revision=sys.argv[2]).to_list()
for row in rows:
    row.pop("oracle_context", None)
json.dump(rows, open(sys.argv[3], "w"), indent=1)
"""


def export_rows(harness: Path, revision: str, dest: Path) -> None:
    """The dataset rows as a JSON list, the local format upstream's DatasetLoader reads."""
    _run(
        [uv_executable(), "run", "--locked", "--no-dev", "python", "-c", EXPORT_ROWS,
         DATASET, revision, str(dest.resolve())],
        harness,
        f"exporting {DATASET}@{revision[:10]}",
    )  # fmt: skip


def build_prompts(harness: Path, rows_path: Path, dest: Path) -> dict[str, str]:
    """scenario_id -> upstream's task-only agent prompt, written by its own prompt builder."""
    if dest.exists():
        shutil.rmtree(dest)  # the builder refuses to overwrite a run
    module = "swe_opt.prep.prompt.build_task_only_prompts"
    _run(
        [uv_executable(), "run", "--locked", "--no-dev", "python", "-m", module,
         "--dataset_path", str(rows_path.resolve()), "--out_root", str(dest.resolve()), "--run_id", "task_only"],
        harness,
        "building prompts with upstream's build_task_only_prompts",
    )  # fmt: skip
    # Instance dirs are named by upstream's safe_id(); the row.json next to each prompt says which scenario it is.
    prompts = {}
    for row_file in sorted(dest.glob("*/instances/*/row.json")):
        scenario_id = json.loads(row_file.read_text(encoding="utf-8"))["scenario_id"]
        prompts[scenario_id] = (row_file.parent / "prompt.md").read_bytes().decode("utf-8")
    return prompts


def repo_dir(row: dict[str, Any]) -> str:
    return f"/repos/{LIBRARIES[row['repo']]}"


def base_image(row: dict[str, Any]) -> str:
    baseline = row["docker"]["baseline"]
    return f"{baseline['tag']}@{baseline['digest']}"


def build_task(row: dict[str, Any], prompt: str, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    (dest / "environment").mkdir(parents=True)
    (dest / "tests").mkdir()
    (dest / "task.toml").write_text(TASK_TOML.format(scenario_id=row["scenario_id"], repo=row["repo"]))
    (dest / "instruction.md").write_text(prompt, encoding="utf-8", newline="")
    (dest / "environment" / "Dockerfile").write_text(DOCKERFILE.format(image=base_image(row), repo_dir=repo_dir(row)))
    (dest / "tests" / "core_tests.json").write_text(json.dumps(row["core_tests"], indent=1))
    test_sh = dest / "tests" / "test.sh"
    test_sh.write_text(TEST_SH.format(repo_dir=repo_dir(row)), newline="\n")
    test_sh.chmod(0o755)


def load_rows(prepared: PreparedDataset) -> dict[str, dict[str, Any]]:
    rows = json.loads((prepared.path.parent / ROWS_FILE).read_text(encoding="utf-8"))
    return {r["scenario_id"]: r for r in rows}


def run_grader(args: list[str], cwd: Path, env: dict[str, str], log_path: Path) -> int:
    with log_path.open("w", encoding="utf-8") as log:
        return subprocess.run(args, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, check=False).returncode


class SweOpt(Benchmark):
    name = "swe-opt"
    description = "SWE-Opt (102 performance tasks: pandas, xarray, scikit-learn), timed by upstream's harness"
    default_version = "1.0.0"
    primary_metric = "improved_rate"
    agent_network = "locked"
    agent_import_path = PATCH_CAPTURING_PI
    quiet_postprocess = True

    def prepare(self, ctx: PrepareContext) -> PreparedDataset:
        release = RELEASES.get(ctx.version)
        if release is None:
            raise PrepareError(f"Unknown {self.name} version {ctx.version!r}; known: {', '.join(RELEASES)}")
        harness, rows_path, tasks_dir = ctx.cache_dir / "src", ctx.cache_dir / ROWS_FILE, ctx.cache_dir / "tasks"
        marker = ctx.cache_dir / PREPARED_MARKER
        stamp = f"{release.commit} {release.revision} {TASK_FORMAT}"
        if (
            ctx.force
            or not marker.exists()
            or marker.read_text(encoding="utf-8").strip() != stamp
            or not rows_path.is_file()
            or not tasks_dir.is_dir()
        ):
            marker.unlink(missing_ok=True)
            fetch_harness(harness, release.commit)
            export_rows(harness, release.revision, rows_path)
            rows = json.loads(rows_path.read_text(encoding="utf-8"))
            unknown = sorted({r["repo"] for r in rows} - set(LIBRARIES))
            if unknown:
                raise PrepareError(f"Rows for repos without a known layout: {unknown}")
            prompts = build_prompts(harness, rows_path, ctx.cache_dir / PROMPTS_DIR)
            missing = sorted({r["scenario_id"] for r in rows} - set(prompts))
            if missing:
                raise PrepareError(f"Upstream's prompt builder wrote no prompt for {missing[:5]}")
            if tasks_dir.exists():
                shutil.rmtree(tasks_dir)
            for row in rows:
                build_task(row, prompts[row["scenario_id"]], tasks_dir / row["scenario_id"])
            marker.write_text(stamp, encoding="utf-8")

        rows = json.loads(rows_path.read_text(encoding="utf-8"))
        if len(rows) != release.n_tasks:
            raise PrepareError(
                f"Expected {release.n_tasks} tasks in {DATASET}@{release.revision[:10]}, found {len(rows)}; "
                "re-run with force to fetch again"
            )
        tasks = sorted(r["scenario_id"] for r in rows)
        groups = {r["scenario_id"]: LIBRARIES[r["repo"]] for r in rows}
        return PreparedDataset(task_names=tasks, path=tasks_dir, groups=groups)

    def validate_profile(self, profile: AgentProfile) -> list[str]:
        errors = super().validate_profile(profile)
        if profile.max_turns != MAX_TURNS:
            errors.append(
                f"{self.name}'s prompt gives the agent {MAX_TURNS} turns; set max_turns: {MAX_TURNS} in the profile "
                f"(it is {profile.max_turns})"
            )
        return errors

    def task_images(self, prepared: PreparedDataset, task_names: list[str]) -> dict[str, str]:
        rows = load_rows(prepared)
        return {t: base_image(rows[t]) for t in task_names if t in rows}

    def postprocess(self, ctx: ChunkContext) -> None:
        """Grade one trial at a time with upstream's run_evaluation, so no two timed containers overlap."""
        # Absolute: upstream runs with the SWE-Opt checkout as its working directory.
        cache_dir = ctx.prepared.path.parent.resolve()
        rows = load_rows(ctx.prepared)
        grading_root = cache_dir / "grading"  # upstream's results_root; anchors/ is shared by every run
        for trial_dir, data in trial_results(ctx.job_dir):
            if (trial_dir / GRADE_FILE).is_file():
                continue  # graded before a resume
            task = task_name(data)
            trial_name = data.get("trial_name", trial_dir.name)
            patch = trial_dir / "agent" / PATCH_FILE
            patch_text = patch.read_text(encoding="utf-8", errors="replace") if patch.is_file() else ""
            if task not in rows:
                grade = {"status": "unknown_task", "patch_bytes": len(patch_text.encode())}
            elif not patch.is_file():
                grade = {"status": "no_patch_file", "patch_bytes": 0}
            elif not patch_text.strip():
                grade = {"status": "empty_patch", "patch_bytes": 0}
            else:
                grade = self._grade(ctx, cache_dir, grading_root, rows[task], trial_name, patch_text)
            capture_log = trial_dir / "agent" / f"{PATCH_FILE}.log"
            issues = pipeline_issues(
                sandbox_reward(data),
                grade,
                capture_log.read_text(encoding="utf-8", errors="replace") if capture_log.is_file() else "",
                trial_failed=bool(data.get("exception_info")),
            )
            for issue in issues:
                ctx.log(f"warning: {self.name} {trial_name}: {issue}")
            _write_grade(trial_dir, **grade, pipeline_issues=issues)

    def _grade(
        self,
        ctx: ChunkContext,
        cache_dir: Path,
        grading_root: Path,
        row: dict[str, Any],
        trial_name: str,
        patch_text: str,
    ) -> dict[str, Any]:
        scenario_id = row["scenario_id"]
        experiment_id = f"{ctx.run_dir.name}__{trial_name}"
        out = (ctx.run_dir / "grading" / trial_name).resolve()
        inference = out / "inference"
        if out.exists():
            shutil.rmtree(out)
        instance = inference / "instances" / scenario_id
        instance.mkdir(parents=True)
        (instance / "completion.txt").write_text(patch_text, encoding="utf-8")
        (instance / "meta.json").write_text(json.dumps({"scenario_id": scenario_id, "trial": trial_name}))
        meta = {"run_id": experiment_id, "prompt_dataset_meta": {"dataset_path": str(cache_dir / ROWS_FILE)}}
        (inference / "INFERENCE_META.json").write_text(json.dumps(meta, indent=2))

        args = [
            uv_executable(), "run", "--locked", "--no-dev", "python", "-m", "swe_opt.harness.run_evaluation",
            "--scenario_id", scenario_id,
            "--inference_run_dir", str(inference),
            "--results_root", str(grading_root),
        ]  # fmt: skip
        returncode = run_grader(args, cache_dir / "src", ctx.env, out / "run_evaluation.log")

        # Upstream writes per-experiment results next to the shared anchors; keep them with the run instead.
        evals = grading_root / "evals" / experiment_id
        if evals.is_dir():
            shutil.move(str(evals), str(out / "eval"))
        report_path = out / "eval" / "instances" / scenario_id / "comparisons" / "baseline_vs_llm" / "report.json"
        report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else None
        return {
            "status": "graded" if report else "no_report",
            "patch_bytes": len(patch_text.encode()),
            "returncode": returncode,
            "grading_dir": str(out),
            "report": _slim(report) if report else None,
        }

    def metrics(self, record: TrialRecord) -> dict[str, float]:
        metrics: dict[str, float] = {}
        if "reward" in record.rewards:
            metrics["reward_in_sandbox"] = record.rewards["reward"]
        path = Path(record.trial_dir) / GRADE_FILE
        if not path.is_file():
            return metrics
        grade = json.loads(path.read_text(encoding="utf-8"))
        metrics["patch_bytes"] = float(grade["patch_bytes"])
        metrics["pipeline_issue"] = float(bool(grade.get("pipeline_issues")))
        if grade["status"] == "empty_patch":
            return metrics | score({"patch_ok": False, "tests_ok": False, "measurement_status": "patch_failed"})
        if grade["status"] == "graded":
            return metrics | score(grade["report"])
        return metrics  # no result from the grader: unscored


def sandbox_reward(result: dict[str, Any]) -> float | None:
    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    return float(rewards["reward"]) if "reward" in rewards else None


def pipeline_issues(sandbox: float | None, grade: dict[str, Any], capture_log: str, trial_failed: bool) -> list[str]:
    """Signs that the setup, not the model, decided the outcome: the in-sandbox core tests (tests/test.sh) and
    upstream's grader see the same tree, so they should agree."""
    issues = []
    status = grade["status"]
    if status == "unknown_task":
        issues.append("the trial's task isn't in the prepared rows")
    if sandbox is None and not trial_failed:
        issues.append("the in-sandbox core tests left no reward (tests/test.sh didn't run or crashed)")
    if status == "no_patch_file":
        issues.append(f"agent/{PATCH_FILE} is missing: the patch was never captured")
    elif capture_log.strip():
        issues.append(f"patch capture reported errors, see agent/{PATCH_FILE}.log")
    if status == "empty_patch" and sandbox == 0.0:
        issues.append("core tests fail in the sandbox on the unchanged baseline: the task environment is broken")
    if status == "no_report":
        log = Path(grade["grading_dir"]) / "run_evaluation.log"
        issues.append(f"run_evaluation wrote no report (exit {grade['returncode']}), see {log}")
    if status == "graded":
        report = grade["report"]
        if not report["patch_ok"]:
            issues.append("the captured patch didn't apply in grading")
        elif sandbox == 1.0 and not report["tests_ok"]:
            issues.append("core tests pass in the sandbox but fail in grading")
        elif sandbox == 0.0 and report["tests_ok"]:
            issues.append("core tests fail in the sandbox but pass in grading")
    return issues


def _slim(report: dict[str, Any]) -> dict[str, Any]:
    keep = ("decision", "harmonic_mean_ratio_reliable", "harmonic_mean_ratio_stable", "reason")
    return {
        "measurement_status": report.get("measurement_status"),
        "patch_ok": report.get("patch_ok"),
        "tests_ok": report.get("tests_ok"),
        "reason": report.get("reason"),
        "metric_decisions": {
            name: {k: d.get(k) for k in keep} for name, d in (report.get("metric_decisions") or {}).items()
        },
    }


def score(report: dict[str, Any]) -> dict[str, float]:
    """One trial's share of the paper's numbers (upstream swe_opt/reporting/aggregate_experiments.py).

    Averaged over all trials, ``<m>_improved`` is the improved rate and ``improved_rate`` the overall mean of
    the three. ``<m>_factor`` is set only for improved or regressed verdicts, so its mean over the trials that
    have it is upstream's mean improvement factor.
    """
    decisions = report.get("metric_decisions") or {}
    metrics = {
        "patch_ok": float(bool(report.get("patch_ok"))),
        "tests_ok": float(bool(report.get("tests_ok"))),
        "measurable": float(report.get("measurement_status") == "evaluated"),
    }
    for upstream, prefix in METRICS.items():
        decision = decisions.get(upstream) or {}
        verdict = decision.get("decision")
        for name in ("improved", "regressed", "conflicting"):
            metrics[f"{prefix}_{name}"] = float(verdict == name)
        factor = decision.get("harmonic_mean_ratio_reliable")
        if verdict in {"improved", "regressed"} and isinstance(factor, (int, float)):
            metrics[f"{prefix}_factor"] = float(factor)
    metrics["improved_rate"] = sum(metrics[f"{p}_improved"] for p in METRICS.values()) / len(METRICS)
    return metrics


def _write_grade(trial_dir: Path, *, status: str, patch_bytes: int, **extra: Any) -> None:
    payload = {"status": status, "patch_bytes": patch_bytes, **extra}
    (trial_dir / GRADE_FILE).write_text(json.dumps(payload, indent=2), encoding="utf-8")
