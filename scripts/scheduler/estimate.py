"""How long a scheduler item still takes, from the durations of finished trials."""

import json
import statistics
from datetime import datetime, timedelta
from pathlib import Path

import yaml
from state import Item

MIN_TRIALS_TO_SCALE = 10


def trial_minutes(trial_dir: Path) -> float | None:
    """Duration of a finished trial's last attempt."""
    attempts = sorted(trial_dir.glob("attempt-*"), key=lambda path: int(path.name.split("-")[1]))
    if not attempts or not (trial_dir / "outcome.json").is_file():
        return None
    try:
        result = json.loads((attempts[-1] / "result.json").read_text(encoding="utf-8"))
        length = datetime.fromisoformat(result["finished_at"]) - datetime.fromisoformat(result["started_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None  # e.g. Harbor wrote no result
    return length.total_seconds() / 60


def task_of(trial_dir: Path) -> str:
    return trial_dir.name.rsplit("__r", 1)[0]


def earlier_minutes(runs: Path, dataset: str, model: str) -> dict[str, float]:
    """SCHED-26: per task, the mean duration of its trials with this dataset and model."""
    found: dict[str, list[float]] = {}
    # Finished runs are sorted into folders, e.g. runs/archive/features/<run>/.
    for setup_file in [file for depth in ("*", "*/*", "*/*/*") for file in runs.glob(f"{depth}/setup.yaml")]:
        setup = yaml.safe_load(setup_file.read_text(encoding="utf-8"))
        if setup.get("dataset") != dataset or setup.get("model", {}).get("id") != model:
            continue
        for trial_dir in setup_file.parent.glob("trials/*"):
            minutes = trial_minutes(trial_dir)
            if minutes is not None:
                found.setdefault(task_of(trial_dir), []).append(minutes)
    return {task: statistics.mean(values) for task, values in found.items()}


def finished_trials(runs: Path, item: Item) -> list[Path]:
    if item.run_dir is None:
        return []
    return [path.parent for path in (runs / item.run_dir).glob("trials/*/outcome.json")]


def error_count(runs: Path, item: Item) -> int:
    records = [trial / "outcome.json" for trial in finished_trials(runs, item)]
    return sum(json.loads(record.read_text(encoding="utf-8"))["error"] is not None for record in records)


def hours_left(runs: Path, item: Item, now: datetime) -> float | None:
    """None = unknown (SCHED-28)."""
    if item.target is None:
        if item.hours is None:
            return None
        elapsed = now - datetime.fromisoformat(item.started) if item.started else timedelta()
        return max(item.hours - elapsed.total_seconds() / 3600, 0)
    if not item.task_minutes:
        return None
    mean = statistics.mean(item.task_minutes.values())
    finished = finished_trials(runs, item)
    done = {task: sum(task_of(trial) == task for trial in finished) for task in item.tasks}
    left = sum((item.repetitions - done[task]) * item.task_minutes.get(task, mean) for task in item.tasks)
    measured = [(trial_minutes(trial), item.task_minutes.get(task_of(trial), mean)) for trial in finished]
    pairs = [(actual, expected) for actual, expected in measured if actual is not None]
    if len(pairs) >= MIN_TRIALS_TO_SCALE:  # SCHED-27
        left *= sum(actual for actual, _ in pairs) / sum(expected for _, expected in pairs)
    return left / item.concurrency / 60
