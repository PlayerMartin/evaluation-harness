"""results.jsonl, summary.json and runs/log.jsonl (RES-6, RES-8, RES-10)."""

import json
from dataclasses import asdict
from pathlib import Path

from evalharness.files import write_atomic
from evalharness.outcome import TrialRecord


def outcome_path(run_dir: Path, trial_id: str) -> Path:
    return run_dir / "trials" / trial_id / "outcome.json"


def write_outcome(run_dir: Path, record: TrialRecord) -> None:
    write_atomic(outcome_path(run_dir, record.trial_id), json.dumps(asdict(record), indent=2) + "\n")


def read_records(run_dir: Path, trial_ids: list[str]) -> list[TrialRecord]:
    """RES-6: the trials with a final outcome, in the given (EXEC-4) order."""
    records = []
    for trial_id in trial_ids:
        path = outcome_path(run_dir, trial_id)
        if path.is_file():
            records.append(TrialRecord(**json.loads(path.read_text(encoding="utf-8"))))
    return records


def summary(records: list[TrialRecord], planned: int) -> dict[str, int]:
    """RES-8, RES-9: counts and totals only; null counts as 0."""
    return {
        "trials": planned,
        "passed": sum(1 for r in records if r.outcome == "passed"),
        "failed": sum(1 for r in records if r.outcome == "failed"),
        "error": sum(1 for r in records if r.outcome == "error"),
        "input_tokens": sum(r.input_tokens or 0 for r in records),
        "cache_read_tokens": sum(r.cache_read_tokens or 0 for r in records),
        "output_tokens": sum(r.output_tokens or 0 for r in records),
        "turns": sum(r.turns or 0 for r in records),
    }


def write_results(run_dir: Path, records: list[TrialRecord], planned: int) -> dict[str, int]:
    lines = "".join(json.dumps(asdict(r), separators=(",", ":")) + "\n" for r in records)
    write_atomic(run_dir / "results.jsonl", lines)
    counts = summary(records, planned)
    write_atomic(run_dir / "summary.json", json.dumps(counts, indent=2) + "\n")
    return counts


def log_entry(
    time: str,
    run_name: str,
    invocation: str,
    interrupted: bool,
    counts: dict[str, int],
    records: list[TrialRecord],
    warnings: list[str],
) -> dict[str, object]:
    """RES-10: one line per invocation; a run needs attention if `rerun` or `no_outcome` is non-empty."""
    return {
        "time": time,
        "run": run_name,
        "invocation": invocation,
        "interrupted": interrupted,
        "trials": counts["trials"],
        "passed": counts["passed"],
        "failed": counts["failed"],
        "error": counts["error"],
        "no_outcome": counts["trials"] - len(records),
        "rerun": [f"{r.trial_id} {r.error}" for r in records if r.needs_rerun],
        "warnings": warnings,
    }


def append_log(runs_root: Path, entry: dict[str, object]) -> None:
    runs_root.mkdir(parents=True, exist_ok=True)
    with (runs_root / "log.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry, separators=(",", ":")) + "\n")
