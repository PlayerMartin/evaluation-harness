"""Run the open dev checks one at a time beside the dev-baseline queue; SWE-rebench is re-prepared once it is free."""

import argparse
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WAIT_SECONDS = 300
# The queue's step after the DS SWE-rebench run starts with `uv run`, which syncs the venv; a prepare started at the
# same moment could hold evalharness.exe. So the re-prepare waits this long after that run's dir appears.
AFTER_NEXT_RUN_SECONDS = 300
DS_REBENCH = "deepseek-swe-rebench-dev"  # its tasks are in use until its summary.json exists
NEXT_RUN = "deepseek-promax-dev"  # the queue's step after DS_REBENCH
GLM_REBENCH = "glm-swe-rebench-dev"  # must see the re-prepared SWE-rebench
PYTHON = [sys.executable]
EVALHARNESS = ["uv", "run", "--no-sync", "evalharness"]
LIVE_TIMEOUTS = [
    "QwenLM__qwen-code-3310",
    "TanStack__router-4629",
    "better-auth__better-auth-4175",
    "formbricks__formbricks-6302",
    "taiga-family__taiga-ui-11501",
    "puppeteer__puppeteer-14826",
    "maplibre__maplibre-gl-js-6216",
    "stdlib-js__stdlib-5914",
]
LIVE_GOLD_FAILS = [
    "TanStack__router-4751",
    "TanStack__router-4978",
    "cloudflare__workers-sdk-10032",
    "cloudflare__workers-sdk-10209",
    "excalidraw__excalidraw-9760",
    "recharts__recharts-6124",
    "remotion-dev__remotion-5529",
    "vercel__ai-7326",
    "facebook__stylex-1209",
    "hotwired__turbo-1421",
    "open-gsd__gsd-core-2079",
    "open-gsd__gsd-core-2233",
]
LIVE_PASSING = [
    "aralroca__next-translate-1259",
    "cthackers__adm-zip-559",
    "dsherret__ts-morph-1663",
    "haraka__Haraka-3535",
    "nodejs__undici-5000",
    "playcanvas__engine-9002",
    "vueuse__vueuse-5336",
]
LIVE_CHECK = [*PYTHON, "scripts/live_verifier_check.py"]
ACCEPTANCE = [*PYTHON, "scripts/acceptance.py"]
# In this order, one at a time: verifier-only questions first, the long Harbor re-acceptance last.
STEPS: list[list[str]] = [
    [*LIVE_CHECK, *LIVE_TIMEOUTS],
    [*LIVE_CHECK, *LIVE_GOLD_FAILS],
    [*LIVE_CHECK, "--mode", "tty", "TanStack__router-4978", *LIVE_PASSING],
    [*LIVE_CHECK, "--mode", "twice", "TanStack__router-4978"],
    [*LIVE_CHECK, "--mode", "plain", *LIVE_PASSING],
    [*ACCEPTANCE, "swe-bench-live-multilang", "--split", "dev", "--concurrency", "1"],
]
REBENCH_STEPS: list[list[str]] = [
    [*EVALHARNESS, "prepare", "swe-rebench-07-2026"],
    [
        *ACCEPTANCE,
        "swe-rebench-07-2026",
        "--split",
        "dev",
        "--tasks",
        "danny-avila__LibreChat-13166",
        "--concurrency",
        "1",
    ],
]


def log(message: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} checks: {message}", flush=True)


def run_dirs(repo: Path, name: str) -> list[Path]:
    return sorted((repo / "runs").glob(f"{name}-????????-??????"))


def rebench_state(repo: Path, now: float) -> str:
    """'wait' while SWE-rebench is in use or the queue is starting its next run, 'ready', or 'late' once the GLM
    SWE-rebench run has started (re-preparing then would change tasks under it)."""
    if run_dirs(repo, GLM_REBENCH):
        return "late"
    ds_runs = run_dirs(repo, DS_REBENCH)
    if not ds_runs or not (ds_runs[-1] / "summary.json").exists():
        return "wait"
    next_runs = run_dirs(repo, NEXT_RUN)
    if not next_runs or now - next_runs[-1].stat().st_mtime < AFTER_NEXT_RUN_SECONDS:
        return "wait"
    return "ready"


def run_step(repo: Path, label: str, step: list[str]) -> None:
    log(f"{label} start: " + " ".join(step))
    code = subprocess.run(step, cwd=repo).returncode
    # A failed check is a result to examine, not a reason to skip the others.
    log(f"{label} exit {code}")


def run_rebench_if_ready(repo: Path, rebench_steps: list[list[str]], done: bool) -> bool:
    """Runs the SWE-rebench steps once they are due; returns whether they are done (or can no longer run)."""
    if done:
        return True
    state = rebench_state(repo, time.time())
    if state == "wait":
        return False
    if state == "late":
        log(f"SWE-rebench not re-prepared: {GLM_REBENCH} has already started; re-prepare and check by hand")
        return True
    for number, step in enumerate(rebench_steps, start=1):
        run_step(repo, f"SWE-rebench {number}/{len(rebench_steps)}", step)
    return True


def run_checks(
    repo: Path, steps: list[list[str]], rebench_steps: list[list[str]], first: int, wait_seconds: float
) -> None:
    rebench_done = False
    for number, step in enumerate(steps, start=1):
        rebench_done = run_rebench_if_ready(repo, rebench_steps, rebench_done)
        if number < first:
            continue
        run_step(repo, f"step {number}/{len(steps)}", step)
    while not run_rebench_if_ready(repo, rebench_steps, rebench_done):
        log("waiting for the DS SWE-rebench run to end and the next queue run to start")
        time.sleep(wait_seconds)
    log("all checks done")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Start with `uv run --no-sync python scripts/run_dev_checks.py` after other acceptance runs end. "
        "Before each step, and at the end until it can, it re-prepares SWE-rebench and checks LibreChat once the DS "
        "SWE-rebench run has ended and the queue's next run has started. Each check writes its own results under "
        "runs/. Steps: " + "; ".join(f"{number}: {' '.join(step[1:])}" for number, step in enumerate(STEPS, start=1))
    )
    parser.add_argument("--from", dest="first", type=int, default=1, help="first step to run (after a stop)")
    args = parser.parse_args()
    run_checks(REPO, STEPS, REBENCH_STEPS, args.first, WAIT_SECONDS)


if __name__ == "__main__":
    main()
