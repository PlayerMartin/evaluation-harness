"""scripts/run_dev_checks.py with fake steps: no Docker, Harbor or queue."""

import os
import sys
import time
from pathlib import Path

import run_dev_checks as checks

STAMP = "20261212-084221"
# Appends its last argument to the file named by the first.
STEP = "import sys; open(sys.argv[1], 'a', encoding='utf-8').write(sys.argv[-1] + '\\n')"


def run_dir(repo: Path, name: str, summary: bool = False, age_seconds: float = 3600) -> None:
    path = repo / "runs" / f"{name}-{STAMP}"
    path.mkdir(parents=True)
    if summary:
        (path / "summary.json").write_text("{}\n", encoding="utf-8", newline="\n")
    old = time.time() - age_seconds
    os.utime(path, (old, old))


def step(record: Path, label: str) -> list[str]:
    return [sys.executable, "-c", STEP, str(record), label]


def test_rebench_waits_for_ds_run(tmp_path: Path) -> None:
    """The DS SWE-rebench run still uses the tasks until its summary.json exists."""
    assert checks.rebench_state(tmp_path, time.time()) == "wait"
    run_dir(tmp_path, checks.DS_REBENCH)
    run_dir(tmp_path, checks.NEXT_RUN)
    assert checks.rebench_state(tmp_path, time.time()) == "wait"


def test_rebench_waits_for_next_run_start(tmp_path: Path) -> None:
    """After the DS run, the re-prepare waits until the queue's next run has been going for a while."""
    run_dir(tmp_path, checks.DS_REBENCH, summary=True)
    assert checks.rebench_state(tmp_path, time.time()) == "wait"
    run_dir(tmp_path, checks.NEXT_RUN, age_seconds=10)
    assert checks.rebench_state(tmp_path, time.time()) == "wait"
    assert checks.rebench_state(tmp_path, time.time() + checks.AFTER_NEXT_RUN_SECONDS) == "ready"


def test_rebench_late_once_glm_run_started(tmp_path: Path) -> None:
    """Once the GLM SWE-rebench run exists, re-preparing would change its tasks: too late."""
    run_dir(tmp_path, checks.DS_REBENCH, summary=True)
    run_dir(tmp_path, checks.NEXT_RUN)
    run_dir(tmp_path, checks.GLM_REBENCH)
    assert checks.rebench_state(tmp_path, time.time()) == "late"


def test_rebench_runs_between_checks_once(tmp_path: Path) -> None:
    """Ready from the start: the SWE-rebench steps run once, before the first check; a --from skips earlier checks."""
    run_dir(tmp_path, checks.DS_REBENCH, summary=True)
    run_dir(tmp_path, checks.NEXT_RUN)
    record = tmp_path / "record.txt"
    steps = [step(record, "check1"), step(record, "check2"), step(record, "check3")]
    rebench = [step(record, "prepare"), step(record, "librechat")]
    checks.run_checks(tmp_path, steps, rebench, first=2, wait_seconds=0)
    assert record.read_text(encoding="utf-8").splitlines() == ["prepare", "librechat", "check2", "check3"]


def test_rebench_after_checks_when_late_to_free(tmp_path: Path) -> None:
    """Not ready during the checks: the script waits at the end until it is, then runs the SWE-rebench steps."""
    record = tmp_path / "record.txt"

    # The last check finishes the DS run and starts the next one, as the queue would meanwhile.
    finish = (
        "import sys, os, pathlib, time; r = pathlib.Path(sys.argv[1]); "
        f"d = r / 'runs' / '{checks.DS_REBENCH}-{STAMP}'; d.mkdir(parents=True); (d / 'summary.json').write_text('{{}}'); "
        f"n = r / 'runs' / '{checks.NEXT_RUN}-{STAMP}'; n.mkdir(); t = time.time() - 3600; os.utime(n, (t, t))"
    )
    steps = [step(record, "check1"), [sys.executable, "-c", finish, str(tmp_path)]]
    rebench = [step(record, "prepare")]
    checks.run_checks(tmp_path, steps, rebench, first=1, wait_seconds=0)
    assert record.read_text(encoding="utf-8").splitlines() == ["check1", "prepare"]


def test_rebench_skipped_when_late(tmp_path: Path) -> None:
    """The GLM SWE-rebench run already started: the SWE-rebench steps are skipped, the checks still run."""
    run_dir(tmp_path, checks.DS_REBENCH, summary=True)
    run_dir(tmp_path, checks.NEXT_RUN)
    run_dir(tmp_path, checks.GLM_REBENCH)
    record = tmp_path / "record.txt"
    checks.run_checks(tmp_path, [step(record, "check1")], [step(record, "prepare")], first=1, wait_seconds=0)
    assert record.read_text(encoding="utf-8").splitlines() == ["check1"]
