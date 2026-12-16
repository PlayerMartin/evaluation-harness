"""scripts/queue_dev_rerun_regrade.py with fake commands: no Docker, Harbor, Pi or model endpoint."""

import json
import os
import sys
import time
from pathlib import Path

import pytest
import queue_dev_rerun_regrade as rr
import yaml
from queue_dev_rerun_regrade import Step

from evalharness.benchmarks.swe_bench_live_multilang.adapter import FLAKY_GOLD, GOLD_FAILS, VERIFIER_TIMEOUT
from evalharness.dataset import read_split, write_split
from evalharness.split import Split

REPO = Path(__file__).resolve().parent.parent
DATASET = "bench"
RUN = "runs/dev-baselines/ds-bench-dev-20261214-000000"
HARDWARE = sorted(rr.HARDWARE_TASKS)[0]
OLD = time.time() - 3600  # attempts graded before the re-prepare
PREPARED = time.time() - 1800

# Appends its last argument to the file named by the first, then exits with the code in the middle.
STEP = "import sys; open(sys.argv[1], 'a', encoding='utf-8').write(sys.argv[-1] + '\\n'); sys.exit(int(sys.argv[2]))"
TASKLIST = (
    "import sys, pathlib; p = pathlib.Path(sys.argv[1]); n = int(p.read_text()) + 1 if p.exists() else 1; "
    "p.write_text(str(n)); print('\"evalharness.exe\",\"123\"' if n <= int(sys.argv[2]) else 'INFO: none')"
)
HEARTBEAT = (
    "import sys, time, pathlib\np = pathlib.Path(sys.argv[1])\ni = 0\nwhile True:\n"
    "    i += 1\n    p.write_text(str(i))\n    time.sleep(0.05)\n"
)
# A fake `evalharness run|regrade <run-dir>`: logs the call and the trials without outcome.json, then gives each of
# them a new attempt and a passed outcome, as a resume or a regrade would.
FAKE_EVALHARNESS = """\
import json, sys, pathlib
log, command, run_dir = sys.argv[1], sys.argv[2], pathlib.Path(sys.argv[3])
todo = sorted(p.name for p in (run_dir / "trials").iterdir() if not (p / "outcome.json").exists())
open(log, "a", encoding="utf-8").write(json.dumps([command, sys.argv[3], todo]) + "\\n")
for name in todo:
    number = len(list((run_dir / "trials" / name).glob("attempt-*"))) + 1  # EXEC-17
    attempt = run_dir / "trials" / name / f"attempt-{number}-bbbbbbbb"
    attempt.mkdir()
    (attempt / "harbor.log").write_text("new attempt")
    (run_dir / "trials" / name / "outcome.json").write_text(json.dumps({"reward": 1.0, "error": None}))
"""


def step(log: Path, label: str, code: int = 0) -> Step:
    return Step("command", (sys.executable, "-c", STEP, str(log), str(code), label))


def logged(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def assert_stopped(beat: Path) -> None:
    before = beat.read_text()
    time.sleep(0.4)
    assert beat.read_text() == before


def run(repo: Path, steps: list[Step], first: int = 1, last: int = 99, running_calls: int = 0) -> int:
    fake = repo / "fake_evalharness.py"
    fake.write_text(FAKE_EVALHARNESS, encoding="utf-8")
    return rr.run_queue(
        repo,
        steps,
        first,
        last,
        [sys.executable, "-c", HEARTBEAT, str(repo / "beat")],
        [sys.executable, "-c", TASKLIST, str(repo / "tasklist-calls"), str(running_calls)],
        0.01,
        [sys.executable, str(fake), str(repo / "evalharness-calls")],
    )


def calls(repo: Path) -> list[list[object]]:
    return [json.loads(line) for line in logged(repo / "evalharness-calls")]


def make_dataset(repo: Path, dev: list[str], eval_: list[str]) -> None:
    dataset_dir = repo / "datasets" / DATASET
    dataset_dir.mkdir(parents=True)
    write_split(dataset_dir, Split(0.3, 0, tuple(dev), tuple(eval_)))
    (dataset_dir / "index.jsonl").write_text("", encoding="utf-8")
    os.utime(dataset_dir / "index.jsonl", (PREPARED, PREPARED))


def make_trial(
    repo: Path, trial_id: str, error: str | None = None, reward: float | None = 0.0, at: float = OLD
) -> Path:
    """A trial of RUN with one attempt whose harbor.log was last written at `at`."""
    run_dir = repo / RUN
    if not (run_dir / "setup.yaml").exists():
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "setup.yaml").write_text(yaml.safe_dump({"dataset": DATASET, "split": "dev"}), encoding="utf-8")
    trial = run_dir / "trials" / trial_id
    attempt = trial / "attempt-1-aaaaaaaa"
    attempt.mkdir(parents=True)
    (attempt / "harbor.log").write_text("old attempt", encoding="utf-8")
    os.utime(attempt / "harbor.log", (at, at))
    outcome = {"reward": None if error else reward, "error": error}
    (trial / "outcome.json").write_text(json.dumps(outcome), encoding="utf-8")
    return trial


def scenario(repo: Path) -> None:
    """One trial per case the selection rules tell apart."""
    make_dataset(repo, dev=["a", "b", "c", "d", "e", "f", "g", "h", HARDWARE], eval_=["x"])
    make_trial(repo, "a__r1", reward=1.0)  # passed, old → regrade
    make_trial(repo, "b__r1", reward=0.0)  # failed, old → regrade
    make_trial(repo, "c__r1", error="verifier: no reward")  # verifier error → regrade, never re-run
    make_trial(repo, "d__r1", error="provider: 500 Internal Server Error")  # → re-run
    make_trial(repo, "e__r1", error="environment: RuntimeError: health check")  # → re-run
    make_trial(repo, "f__r1", error="harbor: Harbor wrote no result.json")  # → re-run
    make_trial(repo, "g__r1", reward=0.0)  # lost patch, listed as extra → re-run
    make_trial(repo, "h__r1", reward=1.0, at=time.time())  # graded after the re-prepare → nothing
    make_trial(repo, f"{HARDWARE}__r1", error="provider: 500")  # D79 → nothing here
    make_trial(repo, "x__r1", error="provider: 500")  # eval task, never planned by a dev resume → nothing
    make_trial(repo, "gone__r1", error="provider: 500")  # task dropped from the split → nothing


def test_rerun_marks_infra_errors_then_resumes(tmp_path: Path) -> None:
    """D82, EXEC-12: every non-verifier error and the listed extra lose outcome.json before `run <run-dir>` starts;
    verifier errors, hardware tasks (D79) and tasks outside the split keep theirs."""
    scenario(tmp_path)
    assert run(tmp_path, [Step("rerun", target=RUN, extra=("g__r1",))]) == 0
    assert calls(tmp_path) == [["run", RUN, ["d__r1", "e__r1", "f__r1", "g__r1"]]]
    assert (tmp_path / RUN / "trials" / "d__r1" / "outcome.old.json").is_file()


def test_regrade_marks_trials_graded_before_prepare(tmp_path: Path) -> None:
    """EXEC-21, 22: passed, failed and verifier errors graded before the re-prepare are regraded; nothing else."""
    scenario(tmp_path)
    assert run(tmp_path, [Step("regrade", target=RUN)]) == 0
    assert calls(tmp_path) == [["regrade", RUN, ["a__r1", "b__r1", "c__r1", "g__r1"]]]


def test_rerun_before_regrade_never_grades_twice(tmp_path: Path) -> None:
    """The queue's order: a trial re-run after the re-prepare already has the new verifier, so the regrade that
    follows leaves it alone; the lost-patch extra is re-run, not regraded."""
    scenario(tmp_path)
    steps = [Step("rerun", target=RUN, extra=("g__r1",)), Step("regrade", target=RUN)]
    assert run(tmp_path, steps) == 0
    assert calls(tmp_path) == [
        ["run", RUN, ["d__r1", "e__r1", "f__r1", "g__r1"]],
        ["regrade", RUN, ["a__r1", "b__r1", "c__r1"]],
    ]


def test_restart_repeats_nothing(tmp_path: Path) -> None:
    """--from after a finished rerun and regrade: nothing is marked again, the extra included."""
    scenario(tmp_path)
    steps = [Step("rerun", target=RUN, extra=("g__r1",)), Step("regrade", target=RUN)]
    assert run(tmp_path, steps) == 0
    assert run(tmp_path, steps) == 0
    assert calls(tmp_path)[2:] == [["run", RUN, []], ["regrade", RUN, []]]


def test_set_aside_keeps_earlier_copies(tmp_path: Path) -> None:
    """EXEC-21: an existing outcome.old.json is never overwritten."""
    trial = tmp_path / "t"
    trial.mkdir()
    (trial / "outcome.old.json").write_text("first", encoding="utf-8")
    (trial / "outcome.json").write_text("second", encoding="utf-8")
    rr.set_aside(trial / "outcome.json")
    assert (trial / "outcome.old.json").read_text(encoding="utf-8") == "first"
    assert (trial / "outcome.old.2.json").read_text(encoding="utf-8") == "second"
    assert not (trial / "outcome.json").exists()


def test_drop_from_split(tmp_path: Path) -> None:
    """D75: one dev task leaves the split, the rest keep their roles; a second drop changes nothing."""
    make_dataset(tmp_path, dev=["a", "b", "c"], eval_=["x"])
    step_ = Step("drop", target=DATASET, task="b")
    assert run(tmp_path, [step_, step_]) == 0
    split = read_split(tmp_path / "datasets" / DATASET)
    assert (split.dev, split.eval, split.dev_fraction, split.seed) == (("a", "c"), ("x",), 0.3, 0)


def test_drop_of_eval_task_stops_queue(tmp_path: Path) -> None:
    """Only dev drops are planned: an eval task stops the queue with exit 1, the split unchanged."""
    make_dataset(tmp_path, dev=["a"], eval_=["x"])
    log = tmp_path / "log"
    assert run(tmp_path, [Step("drop", target=DATASET, task="x"), step(log, "after")]) == 1
    assert logged(log) == []
    assert read_split(tmp_path / "datasets" / DATASET).eval == ("x",)


def test_move_run(tmp_path: Path) -> None:
    """D86: the finished run moves into runs/dev-baselines/; a second move (a restart) is fine."""
    (tmp_path / "runs" / "glm-x" / "trials").mkdir(parents=True)
    assert run(tmp_path, [Step("move", target="glm-x"), Step("move", target="glm-x")]) == 0
    assert (tmp_path / "runs" / "dev-baselines" / "glm-x" / "trials").is_dir()
    assert not (tmp_path / "runs" / "glm-x").exists()


def test_move_of_missing_run_stops_queue(tmp_path: Path) -> None:
    log = tmp_path / "log"
    assert run(tmp_path, [Step("move", target="nowhere"), step(log, "after")]) == 1
    assert logged(log) == []


def test_steps_in_order_and_from_to(tmp_path: Path) -> None:
    """Steps run once each, in order; --from 2 --to 3 runs only steps 2 and 3."""
    log = tmp_path / "log"
    steps = [step(log, "a"), step(log, "b"), step(log, "c"), step(log, "d")]
    assert run(tmp_path, steps) == 0
    assert run(tmp_path, steps, first=2, last=3) == 0
    assert logged(log) == ["a", "b", "c", "d", "b", "c"]


def test_failed_step_stops_queue_and_cleanup(tmp_path: Path) -> None:
    """A failing command → no later step, exit 1, the cleanup loop stopped."""
    log = tmp_path / "log"
    assert run(tmp_path, [step(log, "a"), step(log, "b", code=2), step(log, "c")]) == 1
    assert logged(log) == ["a", "b"]
    assert_stopped(tmp_path / "beat")


def test_crash_still_stops_cleanup(tmp_path: Path) -> None:
    """An unexpected error (a run dir without setup.yaml) propagates, and the cleanup loop is stopped anyway."""
    (tmp_path / "runs" / "broken" / "trials").mkdir(parents=True)
    with pytest.raises(FileNotFoundError):
        run(tmp_path, [Step("rerun", target="runs/broken")])
    assert_stopped(tmp_path / "beat")


def test_waits_for_running_evalharness(tmp_path: Path) -> None:
    """evalharness running for 3 checks → the first step starts only after the 4th check finds it gone, and the
    cleanup loop already runs while waiting."""
    log = tmp_path / "log"
    record = Step(
        "command",
        (
            sys.executable,
            "-c",
            "import sys, pathlib; c = pathlib.Path(sys.argv[2]).read_text(); b = pathlib.Path(sys.argv[3]).exists()\n"
            "open(sys.argv[1], 'a').write(f'{c} {b}\\n')",
            str(log),
            str(tmp_path / "tasklist-calls"),
            str(tmp_path / "beat"),
        ),
    )
    assert run(tmp_path, [record], running_calls=3) == 0
    assert logged(log) == ["4 True"]
    assert_stopped(tmp_path / "beat")


def test_cleanup_log_written_under_runs(tmp_path: Path) -> None:
    printer = [sys.executable, "-c", "print('cleanup says hi', flush=True)\nimport time\ntime.sleep(30)"]
    steps = [Step("command", (sys.executable, "-c", "import time; time.sleep(1.5)"))]
    tasklist = [sys.executable, "-c", TASKLIST, str(tmp_path / "calls"), "0"]
    assert rr.run_queue(tmp_path, steps, 1, 99, printer, tasklist, 0.01, []) == 0
    [cleanup_log] = (tmp_path / "runs").glob("cleanup-*.log")
    assert "cleanup says hi" in cleanup_log.read_text(encoding="utf-8")


def position(kind: str, target: str = "", command_part: str = "") -> int:
    for index, s in enumerate(rr.STEPS):
        if s.kind == kind and (not target or s.target == target) and (not command_part or command_part in s.command):
            return index
    raise AssertionError(f"no {kind} step {target or command_part}")


def test_real_steps_are_valid() -> None:
    """The real queue: Docker cleanup first (with running leftovers) and last; the GLM run moved and camunda dropped
    before the Live re-prepare; all four datasets re-prepared before the flaky check; the flaky check alone before
    any agent work; re-runs DS first, then all regrades, DS first; no `uv sync`. Reads files only."""
    steps = rr.STEPS
    assert steps[0].command[-3:] == ("scripts/cleanup_docker.py", "--running", "--images")
    assert steps[-1].command[-2:] == ("scripts/cleanup_docker.py", "--images")
    for s in steps:
        if s.kind == "command":
            assert list(s.command[:3]) == rr.UV_RUN, s
    assert position("move", rr.GLM_LIVE_NAME) < position("drop", rr.LIVE) < position("command", command_part="prepare")
    prepares = [i for i, s in enumerate(steps) if "prepare" in s.command]
    assert {steps[i].command[-1] for i in prepares} == {rr.LIVE, "deepswe", "swe-rebench-07-2026", "swe-bench-promax"}
    flaky = [i for i, s in enumerate(steps) if "scripts/acceptance.py" in s.command]
    reruns = [i for i, s in enumerate(steps) if s.kind == "rerun"]
    regrades = [i for i, s in enumerate(steps) if s.kind == "regrade"]
    assert max(prepares) < min(flaky) and max(flaky) < min(reruns) and max(reruns) < min(regrades)
    assert [steps[i].target for i in reruns] == [rr.DS_PROMAX, rr.DS_SWE_REBENCH, rr.DS_LIVE, rr.GLM_LIVE]
    assert [steps[i].target for i in regrades] == [rr.DS_LIVE, rr.GLM_LIVE]
    for i in flaky:
        command = steps[i].command
        assert command[command.index("--concurrency") + 1] == "1" and command[command.index("--repeat") + 1] == "3"
    # The run dirs and listed trials exist (the GLM run may still be in runs/ until step 2 moves it).
    for target in (rr.DS_PROMAX, rr.DS_SWE_REBENCH, rr.DS_LIVE):
        assert (REPO / target / "setup.yaml").is_file(), target
    assert (REPO / rr.GLM_LIVE).is_dir() or (REPO / "runs" / rr.GLM_LIVE_NAME).is_dir()
    assert all((REPO / rr.DS_PROMAX / "trials" / t).is_dir() for t in rr.LOST_PATCH)
    live_dev = set(read_split(REPO / "datasets" / rr.LIVE).dev)
    # D92: the hardware tasks failed their gold check alone and have left the split since.
    assert rr.HARDWARE_TASKS <= live_dev | GOLD_FAILS | VERIFIER_TIMEOUT
    # D80: a task the flaky check found flaky has left the split since.
    assert set(rr.FLAKY_ORACLE_TASKS + rr.FLAKY_COMMIT_TASKS) <= live_dev | FLAKY_GOLD
