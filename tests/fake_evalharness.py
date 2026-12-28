"""Stands in for `evalharness run`: a run dir, one outcome per trial, and a resume that skips finished trials."""

import json
import shutil
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import yaml

TASKS = ["a", "b"]


def main() -> None:
    target = Path(sys.argv[2])
    if target.is_dir():
        run_dir = target
    else:
        name = yaml.safe_load(target.read_text(encoding="utf-8"))["name"]
        if name == "broken":
            sys.exit("error: an image is missing")
        run_dir = Path("runs") / f"{name}-{datetime.now():%Y%m%d-%H%M%S}"
        run_dir.mkdir()
        shutil.copyfile(target, run_dir / "setup.yaml")
    setup = yaml.safe_load((run_dir / "setup.yaml").read_text(encoding="utf-8"))
    try:
        for task in TASKS:
            for repetition in range(1, setup["repetitions"] + 1):
                trial = run_dir / "trials" / f"{task}__r{repetition}"
                if (trial / "outcome.json").exists():
                    continue
                print("trial", trial.name)
                time.sleep(0.2 if setup["name"] == "fast" else 1)
                write_trial(trial, 2)
    except KeyboardInterrupt:
        print("interrupted")


def write_trial(trial: Path, minutes: float, error: str | None = None) -> None:
    attempt = trial / "attempt-1-x"
    attempt.mkdir(parents=True)
    start = datetime(2026, 1, 1)
    times = {"started_at": start.isoformat(), "finished_at": (start + timedelta(minutes=minutes)).isoformat()}
    (attempt / "result.json").write_text(json.dumps(times), encoding="utf-8", newline="\n")
    (trial / "outcome.json").write_text(json.dumps({"error": error}), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
