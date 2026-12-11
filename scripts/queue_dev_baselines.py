"""Run the dev baselines one after another once the current run ends, with the Docker cleanup loop beside them."""

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
WAIT_SECONDS = 600
# The running evalharness holds .venv/Scripts/evalharness.exe open, so `uv sync` must wait until it exits.
EVALHARNESS_EXE = "evalharness.exe"
# Commands as parameters so tests can substitute fakes, per AGENTS.md
TASKLIST = ["tasklist"]
DATASETS = ["swe-rebench-07-2026", "swe-bench-promax", "swe-bench-live-multilang"]
# DS first: it screens (D12), so its baselines matter first; small sources first, so a broken one shows early.
SETUPS = [
    "setups/swe-rebench-07-2026/deepseek-swe-rebench-dev.yaml",
    "setups/swe-bench-promax/deepseek-promax-dev.yaml",
    "setups/swe-bench-live-multilang/deepseek-live-dev.yaml",
    "setups/swe-rebench-07-2026/glm-swe-rebench-dev.yaml",
    "setups/swe-bench-promax/glm-promax-dev.yaml",
    "setups/swe-bench-live-multilang/glm-live-dev.yaml",
]
# G7 (D47, D70): a source whose DS dev baseline solves more than this fails the headroom gate, so its GLM baseline
# would be wasted endpoint time.
SATURATION = 0.85
# The DS run each GLM run waits on.
DS_OF_GLM = {
    "setups/swe-rebench-07-2026/glm-swe-rebench-dev.yaml": "setups/swe-rebench-07-2026/deepseek-swe-rebench-dev.yaml",
    "setups/swe-bench-promax/glm-promax-dev.yaml": "setups/swe-bench-promax/deepseek-promax-dev.yaml",
    "setups/swe-bench-live-multilang/glm-live-dev.yaml": "setups/swe-bench-live-multilang/deepseek-live-dev.yaml",
}
STEPS: list[list[str]] = [
    ["uv", "sync"],  # pyarrow was installed alone while a run held the venv (plan.md todo)
    # Re-prepared: its tasks predate the 5400 s agent timeout (SRB-8); PREP-10 keeps the split.
    ["uv", "run", "evalharness", "prepare", "swe-rebench-07-2026"],
    ["uv", "run", "evalharness", "prepare", "swe-bench-promax"],
    *(["uv", "run", "python", "scripts/acceptance.py", dataset, "--split", "dev"] for dataset in DATASETS),
    *(["uv", "run", "evalharness", "run", setup] for setup in SETUPS),
]


def log(message: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} queue: {message}", flush=True)


def evalharness_running(tasklist: list[str]) -> bool:
    listing = subprocess.run(
        [*tasklist, "/FI", f"IMAGENAME eq {EVALHARNESS_EXE}", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return EVALHARNESS_EXE in listing.stdout


def ds_success(repo: Path, ds_setup: str) -> float | None:
    """Passed over graded trials in the latest run of the setup; None without a finished run."""
    name = yaml.safe_load((repo / ds_setup).read_text(encoding="utf-8"))["name"]
    summaries = sorted((repo / "runs").glob(f"{name}-????????-??????/summary.json"))
    if not summaries:
        return None
    summary = json.loads(summaries[-1].read_text(encoding="utf-8"))
    graded = summary["passed"] + summary["failed"]
    return summary["passed"] / graded if graded else None


def skip_reason(repo: Path, step: list[str]) -> str | None:
    """Why a GLM step is skipped, or None to run it."""
    if step[-1] not in DS_OF_GLM:
        return None
    success = ds_success(repo, DS_OF_GLM[step[-1]])
    if success is None:
        log(f"no DS result for {step[-1]}; running it")
        return None
    if success > SATURATION:
        return f"DS solved {success:.0%} of graded trials, above {SATURATION:.0%} (G7)"
    return None


def run_queue(
    repo: Path,
    steps: list[list[str]],
    first: int,
    cleanup_command: list[str],
    tasklist: list[str],
    wait_seconds: float,
) -> int:
    """The cleanup loop runs from the start, while waiting too, and is stopped however the queue ends."""
    (repo / "runs").mkdir(exist_ok=True)
    cleanup_log = (repo / "runs" / f"cleanup-{datetime.now():%Y%m%d-%H%M%S}.log").open(
        "w", encoding="utf-8", newline="\n"
    )
    cleanup = subprocess.Popen(cleanup_command, cwd=repo, stdout=cleanup_log, stderr=subprocess.STDOUT)
    log(f"cleanup loop started (pid {cleanup.pid}), output in {cleanup_log.name}")
    try:
        while evalharness_running(tasklist):
            log("waiting for the current run to end")
            time.sleep(wait_seconds)
        for number, step in enumerate(steps, start=1):
            if number < first:
                continue
            reason = skip_reason(repo, step)
            if reason:
                log(f"step {number}/{len(steps)} skipped: {reason}")
                continue
            log(f"step {number}/{len(steps)} start: " + " ".join(step))
            code = subprocess.run(step, cwd=repo).returncode
            log(f"step {number}/{len(steps)} exit {code}")
            if code != 0:
                log(f"stopped: fix the failure, then start again with --from {number}")
                return 1
        log("all steps done")
        return 0
    finally:
        cleanup.terminate()
        cleanup.wait()
        cleanup_log.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Start with `uv run --no-sync python scripts/queue_dev_baselines.py`: the running evalharness "
        "holds the venv open. Steps: "
        + "; ".join(f"{number}: {' '.join(step)}" for number, step in enumerate(STEPS, start=1))
    )
    parser.add_argument("--from", dest="first", type=int, default=1, help="first step to run (after a failure)")
    args = parser.parse_args()
    # This interpreter, not `uv run`: terminating uv on Windows could leave the loop's python running.
    cleanup_command = [sys.executable, "scripts/cleanup_docker_loop.py"]
    return run_queue(REPO, STEPS, args.first, cleanup_command, TASKLIST, WAIT_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
