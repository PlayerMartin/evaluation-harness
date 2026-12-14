"""`evalharness regrade <run-dir>`: grade finished trials again without the agent (specs/05-execution.md)."""

import json
import shutil
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.attempt import last_attempt_dir, next_attempt_dir, run_regrade
from evalharness.dataset import tasks_dir
from evalharness.files import write_atomic
from evalharness.outcome import classify, read_attempt, trial_record
from evalharness.results import outcome_path, write_outcome
from evalharness.run import SETUP_FILE, Trial, execute, finish, plan_trials
from evalharness.run_setup import load_setup

# EXEC-26: the agent run's times, which Harbor's regrade leaves null or replaces with its own.
AGENT_RUN_FIELDS = ("started_at", "finished_at", "environment_setup", "agent_setup", "agent_execution")


@dataclass(frozen=True)
class RegradeContext:
    """What every regrade of one invocation shares."""

    run_dir: Path
    dataset_dir: Path
    harbor: list[str]
    env: dict[str, str]


def regrade(
    run_dir: Path,
    runs_root: Path,
    datasets_root: Path,
    harbor: list[str],
    concurrency: int | None,
    environ: Mapping[str, str],
) -> None:
    """Regrade every trial of the run without outcome.json."""
    if not (run_dir / SETUP_FILE).is_file():
        raise EvalHarnessError(f"{run_dir} is not a run dir: no {SETUP_FILE}")
    setup = load_setup(run_dir / SETUP_FILE)  # EXEC-11
    if concurrency is not None and concurrency < 1:
        raise EvalHarnessError(f"--concurrency must be at least 1, got {concurrency}")
    # EXEC-25: everything is checked before the first regrade.
    if shutil.which(harbor[0]) is None:
        raise EvalHarnessError(f"Harbor command {harbor[0]!r} not found; install the project with `uv sync`")
    dataset_dir = datasets_root / setup.dataset
    trials = plan_trials(setup, dataset_dir)

    # Harbor reads task files without an encoding; on Windows that would be cp1252, not UTF-8.
    context = RegradeContext(run_dir, dataset_dir, harbor, {**environ, "PYTHONUTF8": "1"})
    todo = [t for t in trials if not outcome_path(run_dir, t.id).is_file()]  # EXEC-21
    workers = concurrency or setup.concurrency  # EXEC-21: --concurrency replaces the setup's
    print(f"regrade {run_dir}: {len(todo)} of {len(trials)} trials without outcome, {workers} at a time")
    interrupted = execute(workers, todo, lambda trial, stop: regrade_trial(context, trial, stop))
    finish(run_dir, runs_root, trials, "regrade", interrupted)


def regrade_trial(context: RegradeContext, trial: Trial, stop: threading.Event) -> None:
    if stop.is_set():
        return
    trial_dir = context.run_dir / "trials" / trial.id
    source = last_attempt_dir(trial_dir)
    if source is None:
        print(f"{trial.id} not regraded (no attempt)")
        return
    # EXEC-22: only an attempt whose agent finished has a patch worth grading.
    _, error = classify(read_attempt(source))
    if error is not None and not error.startswith("verifier:"):
        print(f"{trial.id} not regraded ({error.split(':')[0]})")
        return
    attempt_dir = next_attempt_dir(trial_dir)
    task_dir = tasks_dir(context.dataset_dir) / trial.task
    try:
        run_regrade(context.harbor, source, task_dir, attempt_dir, context.env)
    except Exception as exc:  # EXEC-6: without a result.json this becomes a `harbor` infrastructure error
        if attempt_dir.is_dir():
            with (attempt_dir / "harbor.log").open("a", encoding="utf-8") as log:
                log.write(f"\nevalharness: {type(exc).__name__}: {exc}\n")
    if attempt_dir.is_dir():
        copy_agent_run(source, attempt_dir)
    files = read_attempt(attempt_dir)
    if stop.is_set() or files.cancelled:  # EXEC-15
        return
    record = trial_record(trial.id, trial.task, files)  # EXEC-24
    write_outcome(context.run_dir, record)
    print(f"{trial.id} {record.outcome}" + (f" ({record.error})" if record.error else ""))


def copy_agent_run(source: Path, attempt_dir: Path) -> None:
    """EXEC-26: the regrade attempt holds the agent run's metrics, since analysis reads only the last attempt."""
    session = source / "pi-session.jsonl"
    if session.is_file():
        shutil.copyfile(session, attempt_dir / "pi-session.jsonl")
    result_path = attempt_dir / "result.json"
    source_result = read_json(source / "result.json")
    result = read_json(result_path)
    if source_result is None or result is None:
        return
    for field in AGENT_RUN_FIELDS:
        result[field] = source_result.get(field)
    write_atomic(result_path, json.dumps(result, indent=2) + "\n")


def read_json(path: Path) -> dict[str, object] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None  # half-written: Harbor was stopped while writing it
    return data if isinstance(data, dict) else None
