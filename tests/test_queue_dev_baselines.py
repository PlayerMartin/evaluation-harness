"""scripts/queue_dev_baselines.py with fake commands: no Docker, Harbor, Pi or model endpoint."""

import json
import shutil
import sys
import time
from pathlib import Path

import acceptance
import pytest
import queue_dev_baselines as dev_queue

from evalharness.benchmarks.swe_bench_promax import adapter as swe_bench_promax
from evalharness.benchmarks.swe_rebench_07_2026 import adapter as swe_rebench_07_2026
from evalharness.pi_agent_dir import check_extensions
from evalharness.run_setup import load_setup

REPO = Path(__file__).resolve().parent.parent
GLM_PROMAX = "setups/swe-bench-promax/glm-promax-dev.yaml"
DS_PROMAX_NAME = "deepseek-promax-dev"

# Appends its last argument to the file named by the first, then exits with the code in the middle (default 0).
STEP = "import sys; open(sys.argv[1], 'a', encoding='utf-8').write(sys.argv[-1] + '\\n'); sys.exit(int(sys.argv[2]))"
# Reports "running" for the first N calls, counted in a file.
TASKLIST = (
    "import sys, pathlib; p = pathlib.Path(sys.argv[1]); n = int(p.read_text()) + 1 if p.exists() else 1; "
    "p.write_text(str(n)); print('\"evalharness.exe\",\"123\"' if n <= int(sys.argv[2]) else 'INFO: none')"
)
# Writes a growing counter to a file until it is killed.
HEARTBEAT = (
    "import sys, time, pathlib\np = pathlib.Path(sys.argv[1])\ni = 0\nwhile True:\n"
    "    i += 1\n    p.write_text(str(i))\n    time.sleep(0.05)\n"
)
# A step that waits (up to 10 s) for the cleanup loop's heartbeat and logs whether it came.
SEES_HEARTBEAT = (
    "import sys, time, pathlib\nfor _ in range(200):\n    if pathlib.Path(sys.argv[2]).exists():\n        break\n"
    "    time.sleep(0.05)\nopen(sys.argv[1], 'a').write(f'heartbeat {pathlib.Path(sys.argv[2]).exists()}\\n')\n"
)


def step(log: Path, label: str, code: int = 0) -> list[str]:
    return [sys.executable, "-c", STEP, str(log), str(code), label]


def tasklist(tmp_path: Path, running_calls: int) -> list[str]:
    return [sys.executable, "-c", TASKLIST, str(tmp_path / "tasklist-calls"), str(running_calls)]


def heartbeat(path: Path) -> list[str]:
    return [sys.executable, "-c", HEARTBEAT, str(path)]


def logged(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def assert_stopped(beat: Path) -> None:
    before = beat.read_text()
    time.sleep(0.4)
    assert beat.read_text() == before


def run(repo: Path, steps: list[list[str]], first: int = 1, running_calls: int = 0) -> int:
    return dev_queue.run_queue(repo, steps, first, heartbeat(repo / "beat"), tasklist(repo, running_calls), 0.01)


def repo_with_ds_run(tmp_path: Path, runs: dict[str, dict[str, int]]) -> Path:
    """A repo with the ProMax setups and DS run summaries, by run dir name."""
    (tmp_path / "setups").mkdir()
    shutil.copytree(REPO / "setups" / "swe-bench-promax", tmp_path / "setups" / "swe-bench-promax")
    for run_name, counts in runs.items():
        (tmp_path / "runs" / run_name).mkdir(parents=True)
        summary = {"trials": sum(counts.values()), "error": 0, **counts}
        (tmp_path / "runs" / run_name / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    return tmp_path


def test_steps_run_in_order(tmp_path: Path) -> None:
    """All steps succeed → each runs once, in order; the queue exits 0."""
    log = tmp_path / "log"
    assert run(tmp_path, [step(log, "a"), step(log, "b"), step(log, "c")]) == 0
    assert logged(log) == ["a", "b", "c"]


def test_failed_step_stops_queue(tmp_path: Path) -> None:
    """A failing step → no later step runs, the queue exits 1 and the cleanup loop is stopped."""
    log = tmp_path / "log"
    assert run(tmp_path, [step(log, "a"), step(log, "b", code=3), step(log, "c")]) == 1
    assert logged(log) == ["a", "b"]
    assert_stopped(tmp_path / "beat")


def test_from_skips_earlier_steps(tmp_path: Path) -> None:
    """--from 2 → step 1 doesn't run, steps 2 and 3 do."""
    log = tmp_path / "log"
    assert run(tmp_path, [step(log, "a"), step(log, "b"), step(log, "c")], first=2) == 0
    assert logged(log) == ["b", "c"]


def test_waits_for_running_evalharness(tmp_path: Path) -> None:
    """evalharness running for 3 checks → no step starts before the 4th check finds it gone."""
    log = tmp_path / "log"
    calls = tmp_path / "tasklist-calls"
    record = [
        sys.executable,
        "-c",
        "import sys, pathlib; open(sys.argv[1], 'a').write(pathlib.Path(sys.argv[2]).read_text() + '\\n')",
        str(log),
        str(calls),
    ]
    assert run(tmp_path, [record], running_calls=3) == 0
    assert logged(log) == ["4"]


def test_evalharness_running_reads_tasklist(tmp_path: Path) -> None:
    """tasklist lists evalharness.exe → running; tasklist's "no tasks" message → not running."""
    assert dev_queue.evalharness_running(tasklist(tmp_path, running_calls=1))
    assert not dev_queue.evalharness_running(tasklist(tmp_path, running_calls=1))


def test_cleanup_runs_while_queue_runs_and_stops_after(tmp_path: Path) -> None:
    """The cleanup loop runs during the steps (and the wait before them) and is stopped when the queue ends."""
    log = tmp_path / "log"
    beat = tmp_path / "beat"
    sees = [sys.executable, "-c", SEES_HEARTBEAT, str(log), str(beat)]
    assert run(tmp_path, [sees], running_calls=2) == 0
    assert logged(log) == ["heartbeat True"]
    assert_stopped(beat)


def test_cleanup_log_written_under_runs(tmp_path: Path) -> None:
    """The cleanup loop's output goes to runs/cleanup-<time>.log."""
    printer = [sys.executable, "-c", "print('cleanup says hi', flush=True)\nimport time\ntime.sleep(30)"]
    log = tmp_path / "log"
    steps = [[sys.executable, "-c", "import time; time.sleep(1.5)"], step(log, "a")]
    assert dev_queue.run_queue(tmp_path, steps, 1, printer, tasklist(tmp_path, 0), 0.01) == 0
    [cleanup_log] = (tmp_path / "runs").glob("cleanup-*.log")
    assert "cleanup says hi" in cleanup_log.read_text(encoding="utf-8")


def test_glm_skipped_when_ds_saturated(tmp_path: Path) -> None:
    """G7: DS solved 36 of 40 (90%) → the GLM step is skipped, the next step still runs."""
    repo = repo_with_ds_run(tmp_path, {f"{DS_PROMAX_NAME}-20261212-010101": {"passed": 36, "failed": 4}})
    log = tmp_path / "log"
    assert run(repo, [step(log, GLM_PROMAX), step(log, "after")]) == 0
    assert logged(log) == ["after"]


def test_glm_runs_at_threshold(tmp_path: Path) -> None:
    """G7 rejects only above 85%: DS solved exactly 17 of 20 → the GLM step runs."""
    repo = repo_with_ds_run(tmp_path, {f"{DS_PROMAX_NAME}-20261212-010101": {"passed": 17, "failed": 3}})
    log = tmp_path / "log"
    assert run(repo, [step(log, GLM_PROMAX)]) == 0
    assert logged(log) == [GLM_PROMAX]


def test_errors_are_not_graded(tmp_path: Path) -> None:
    """Errors don't count: 18 passed, 2 failed, 30 errors = 90% of graded → skipped."""
    repo = repo_with_ds_run(tmp_path, {f"{DS_PROMAX_NAME}-20261212-010101": {"passed": 18, "failed": 2, "error": 30}})
    log = tmp_path / "log"
    assert run(repo, [step(log, GLM_PROMAX)]) == 0
    assert logged(log) == []


@pytest.mark.parametrize("runs", [{}, {f"{DS_PROMAX_NAME}-20261212-010101": {"passed": 0, "failed": 0, "error": 45}}])
def test_glm_runs_without_ds_result(tmp_path: Path, runs: dict[str, dict[str, int]]) -> None:
    """No finished DS run, or one with no graded trial → no evidence of saturation, so the GLM step runs."""
    repo = repo_with_ds_run(tmp_path, runs)
    (repo / "runs").mkdir(exist_ok=True)
    (repo / "runs" / f"{DS_PROMAX_NAME}-20261212-020202").mkdir()  # unfinished: no summary.json
    log = tmp_path / "log"
    assert run(repo, [step(log, GLM_PROMAX)]) == 0
    assert logged(log) == [GLM_PROMAX]


def test_latest_ds_run_counts(tmp_path: Path) -> None:
    """Only the latest DS run of that setup counts; other setups sharing its name prefix are ignored."""
    repo = repo_with_ds_run(
        tmp_path,
        {
            f"{DS_PROMAX_NAME}-20261212-010101": {"passed": 19, "failed": 1},  # older, 95%
            f"{DS_PROMAX_NAME}-20261213-010101": {"passed": 10, "failed": 10},  # latest, 50%
            f"{DS_PROMAX_NAME}-x-20261214-010101": {"passed": 20, "failed": 0},  # another setup's run
        },
    )
    log = tmp_path / "log"
    assert run(repo, [step(log, GLM_PROMAX)]) == 0
    assert logged(log) == [GLM_PROMAX]


def test_real_steps_are_valid() -> None:
    """The real queue: sync first; every dataset prepared before its acceptance and runs; every setup valid, dev ×5,
    the right model; each GLM run after its DS run; SWE-gen-JS parked (D69). Reads files only."""
    steps = dev_queue.STEPS
    assert steps[0] == ["uv", "sync"]
    already_prepared = {p.parent.name for p in (REPO / "datasets").glob("*/split.json")}
    prepared: list[str] = []
    accepted: list[str] = []
    ran: list[str] = []
    for command in steps[1:]:
        assert command[:2] == ["uv", "run"], command
        if command[2:4] == ["evalharness", "prepare"]:
            assert command[4] in (swe_rebench_07_2026.NAME, swe_bench_promax.NAME)
            prepared.append(command[4])
        elif command[2:4] == ["python", "scripts/acceptance.py"]:
            dataset = command[4]
            assert dataset in acceptance.IMAGE_CHECKS
            assert dataset in prepared or dataset in already_prepared, dataset
            assert command[5:] == ["--split", "dev"]
            accepted.append(dataset)
        else:
            assert command[2:4] == ["evalharness", "run"], command
            setup_path = REPO / command[4]
            setup = load_setup(setup_path)
            check_extensions(setup)
            assert setup.dataset in accepted, f"{command[4]} runs before its acceptance"
            assert setup.dataset != "swe-gen-js"
            assert (setup.split, setup.repetitions, setup.model.thinking) == ("dev", 5, "max")
            assert setup.model.id.split("-")[0] == {"deepseek": "deepseek", "glm": "glm"}[setup_path.stem.split("-")[0]]
            if command[4] in dev_queue.DS_OF_GLM:
                assert dev_queue.DS_OF_GLM[command[4]] in ran, f"{command[4]} runs before its DS run"
            else:
                assert setup.model.id.startswith("deepseek")
            ran.append(command[4])
    assert sorted(dev_queue.DS_OF_GLM) == sorted(r for r in ran if "/glm-" in r)
    assert len(ran) == len(set(ran)) == 6
