"""Pipeline stages over plain rows: collect trial results, score them, summarize. Rows live in .jsonl files."""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from evalharness.benchmark import Benchmark
from evalharness.harbor import read_result

PLAN_FILE = "plan.jsonl"
TRIALS_FILE = "trials.jsonl"
GRADES_FILE = "grades.jsonl"
SCORES_FILE = "scores.jsonl"
SUMMARY_FILE = "summary.json"

Row = dict[str, Any]


def read_rows(path: Path) -> list[Row]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_rows(path: Path, rows: list[Row]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    tmp.replace(path)


def collect(run_dir: Path) -> list[Row]:
    """One row per planned trial; a trial without result.json is an error row, never dropped."""
    return [trial_row(run_dir / "trials" / p["trial"], p) for p in read_rows(run_dir / PLAN_FILE)]


def trial_row(trial_dir: Path, planned: Row) -> Row:
    row: Row = {
        "trial": planned["trial"],
        "task": planned["task"],
        "attempt": planned["attempt"],
        "status": "error",
        "exception": None,
        "rewards": {},
        "n_input_tokens": None,
        "n_cache_tokens": None,
        "n_output_tokens": None,
        "agent_sec": None,
        "total_sec": None,
        "pi": {},
        "trial_dir": str(trial_dir),
    }
    result = read_result(trial_dir)
    if result is None:
        return row | {"exception": "NoResult"}
    rewards = (result.verifier_result.rewards if result.verifier_result else None) or {}
    agent = result.agent_result
    numeric = {k: float(v) for k, v in rewards.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    return row | {
        "status": "ok" if numeric else "error",
        "exception": result.exception_info.exception_type if result.exception_info else None,
        "rewards": numeric,
        "n_input_tokens": agent.n_input_tokens if agent else None,
        "n_cache_tokens": agent.n_cache_tokens if agent else None,
        "n_output_tokens": agent.n_output_tokens if agent else None,
        "agent_sec": _seconds(result.agent_execution),
        "total_sec": _seconds(result),
        "pi": dict(agent.metadata or {}) if agent else {},
    }


def _seconds(timing: Any) -> float | None:
    start, end = getattr(timing, "started_at", None), getattr(timing, "finished_at", None)
    return (end - start).total_seconds() if start and end else None


def score(trials: list[Row], grades: list[Row], bench: Benchmark) -> list[Row]:
    """Metrics only for trials whose verifier produced rewards; the rest stay unscored (primary None)."""
    by_trial = {g["trial"]: g for g in grades}
    rows = []
    for t in trials:
        metrics: dict[str, float] = {}
        if t["status"] == "ok":
            grade = by_trial.get(t["trial"])
            metrics = bench.score(t, grade) if bench.score else dict(t["rewards"])
        rows.append({"trial": t["trial"], "task": t["task"], "metrics": metrics, "primary": _primary(metrics, bench)})
    return rows


def _primary(metrics: dict[str, float], bench: Benchmark) -> float | None:
    if bench.primary_metric in metrics:
        return metrics[bench.primary_metric]
    return next(iter(metrics.values())) if len(metrics) == 1 and bench.score is None else None


def summarize(trials: list[Row], scores: list[Row]) -> Row:
    """Unscored trials (errors, failed grading) are counted, not dropped."""
    by_trial = {s["trial"]: s for s in scores}
    ok = [t for t in trials if t["status"] == "ok"]
    primaries = {t["trial"]: by_trial.get(t["trial"], {}).get("primary") for t in ok}
    scored = [v for v in primaries.values() if v is not None]
    per_task: dict[str, list[float]] = {t["task"]: [] for t in trials}
    for t in ok:
        if primaries[t["trial"]] is not None:
            per_task[t["task"]].append(primaries[t["trial"]])
    values: dict[str, list[float]] = defaultdict(list)
    for t in ok:
        for key, value in by_trial.get(t["trial"], {}).get("metrics", {}).items():
            values[key].append(value)
    errors: dict[str, int] = defaultdict(int)
    for t in trials:
        if t["status"] == "error":
            errors[t["exception"] or "unknown"] += 1
    pi_ended: dict[str, int] = defaultdict(int)
    for t in trials:
        pi_ended[str(t.get("pi", {}).get("ended_by"))] += 1
    return {
        "n_trials": len(trials),
        "n_ok": len(ok),
        "n_error": len(trials) - len(ok),
        "errors_by_type": dict(errors),
        "n_tasks": len(per_task),
        "n_scored": len(scored),
        "n_unscored": len(trials) - len(scored),
        "mean_primary": statistics.fmean(scored) if scored else None,
        "mean_primary_missing_as_0": sum(scored) / len(trials) if trials else None,
        # Each metric over the ok trials that report it; a metric a trial leaves out isn't counted as 0.
        "metric_means": {k: statistics.fmean(v) for k, v in sorted(values.items())},
        # pass@k for binary rewards: share of all tasks solved in at least one attempt
        "any_attempt_solved": (
            sum(1 for v in per_task.values() if v and max(v) >= 1.0) / len(per_task) if per_task else None
        ),
        "pi_ended_by": dict(pi_ended),
        "pi_turn_limit_hit": sum(1 for t in trials if t.get("pi", {}).get("turn_limit_hit")),
    }


def report(run_dir: Path, bench: Benchmark) -> Row:
    """trials.jsonl (+ grades.jsonl) -> scores.jsonl + summary.json."""
    trials = read_rows(run_dir / TRIALS_FILE)
    scores = score(trials, read_rows(run_dir / GRADES_FILE), bench)
    write_rows(run_dir / SCORES_FILE, scores)
    summary = {"run_id": run_dir.name, "benchmark": bench.name, "primary_metric": bench.primary_metric}
    summary |= summarize(trials, scores)
    (run_dir / SUMMARY_FILE).write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary
