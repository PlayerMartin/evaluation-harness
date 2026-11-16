"""Turn Harbor job directories into one flat results table (JSON lines)."""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from evalharness.core.benchmark import Benchmark

RESULTS_FILE = "results.jsonl"


@dataclass
class TrialRecord:
    run_id: str
    benchmark: str
    version: str
    profile: str
    profile_hash: str
    model: str
    chunk: str
    task_name: str
    trial_name: str
    status: str  # "ok" = verifier produced rewards, "error" = no rewards (infra/agent crash)
    exception_type: str | None = None
    rewards: dict[str, float] = field(default_factory=dict)
    metrics: dict[str, float] = field(default_factory=dict)
    primary: float | None = None
    n_input_tokens: int | None = None
    n_cache_tokens: int | None = None
    n_output_tokens: int | None = None
    agent_sec: float | None = None
    total_sec: float | None = None
    trial_dir: str = ""
    trajectory_path: str | None = None


@dataclass(frozen=True)
class RunMeta:
    run_id: str
    benchmark: str
    version: str
    profile: str
    profile_hash: str
    model: str


def collect_job(job_dir: Path, meta: RunMeta, benchmark: Benchmark) -> list[TrialRecord]:
    records = []
    for result_path in sorted(job_dir.glob("*/result.json")):
        data = json.loads(result_path.read_text(encoding="utf-8"))
        record = _record_from_result(data, result_path.parent, job_dir.name, meta)
        if record.status == "ok":
            record.metrics = benchmark.metrics(record)
            record.primary = _primary(record.metrics, benchmark.primary_metric)
        records.append(record)
    return records


def _record_from_result(data: dict[str, Any], trial_dir: Path, chunk: str, meta: RunMeta) -> TrialRecord:
    verifier = data.get("verifier_result") or {}
    agent = data.get("agent_result") or {}
    exception = data.get("exception_info") or {}
    rewards = {k: float(v) for k, v in (verifier.get("rewards") or {}).items() if _is_number(v)}
    trajectory = trial_dir / "agent" / "trajectory.json"
    return TrialRecord(
        **asdict(meta),
        chunk=chunk,
        task_name=data.get("task_name", trial_dir.name),
        trial_name=data.get("trial_name", trial_dir.name),
        status="ok" if rewards else "error",
        exception_type=exception.get("exception_type"),
        rewards=rewards,
        n_input_tokens=agent.get("n_input_tokens"),
        n_cache_tokens=agent.get("n_cache_tokens"),
        n_output_tokens=agent.get("n_output_tokens"),
        agent_sec=_duration(data.get("agent_execution")),
        total_sec=_duration({"started_at": data.get("started_at"), "finished_at": data.get("finished_at")}),
        trial_dir=str(trial_dir),
        trajectory_path=str(trajectory) if trajectory.exists() else None,
    )


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _primary(metrics: dict[str, float], key: str) -> float | None:
    if key in metrics:
        return metrics[key]
    if len(metrics) == 1:
        return next(iter(metrics.values()))
    return None


def _duration(timing: dict[str, Any] | None) -> float | None:
    if not timing or not timing.get("started_at") or not timing.get("finished_at"):
        return None
    start = datetime.fromisoformat(timing["started_at"])
    end = datetime.fromisoformat(timing["finished_at"])
    return (end - start).total_seconds()


def write_chunk_records(run_dir: Path, chunk: str, records: Iterable[TrialRecord]) -> None:
    """Replace the chunk's records in results.jsonl (atomically), so a re-collected chunk isn't counted twice."""
    path = run_dir / RESULTS_FILE
    kept = [r for r in load_records(run_dir) if r.chunk != chunk]
    tmp = path.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(json.dumps(asdict(r)) + "\n" for r in [*kept, *records]), encoding="utf-8")
    tmp.replace(path)


def load_records(run_dir: Path) -> list[TrialRecord]:
    path = run_dir / RESULTS_FILE
    if not path.exists():
        return []
    return [TrialRecord(**json.loads(line)) for line in path.read_text(encoding="utf-8").splitlines() if line]


def summarize(records: list[TrialRecord]) -> dict[str, Any]:
    """Scores over trials that have one, plus how many don't (errors, failed re-grades) and a mean that counts those as 0."""
    ok = [r for r in records if r.status == "ok"]
    scored = [r.primary for r in ok if r.primary is not None]
    per_task: dict[str, list[float]] = {r.task_name: [] for r in records}
    for r in ok:
        if r.primary is not None:
            per_task[r.task_name].append(r.primary)
    errors: dict[str, int] = defaultdict(int)
    for r in records:
        if r.status == "error":
            errors[r.exception_type or "unknown"] += 1
    return {
        "n_trials": len(records),
        "n_ok": len(ok),
        "n_error": len(records) - len(ok),
        "errors_by_type": dict(errors),
        "n_tasks": len({r.task_name for r in records}),
        "n_scored": len(scored),
        "n_unscored": len(records) - len(scored),
        "mean_primary": statistics.fmean(scored) if scored else None,
        "mean_primary_missing_as_0": sum(scored) / len(records) if records else None,
        # pass@k for binary rewards: share of all tasks solved in at least one attempt
        "any_attempt_solved": (
            sum(1 for v in per_task.values() if v and max(v) >= 1.0) / len(per_task) if per_task else None
        ),
    }
