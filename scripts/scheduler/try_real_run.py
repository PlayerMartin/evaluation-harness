"""Try the scheduler's commands on a small real run: waits for the current run, ~1 hour, uses the endpoint."""

import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from estimate import finished_trials
from scheduler import MAIN, ROOT, RUNS
from state import Item, State, is_locked, load, queue_dir
from step import DOCKER, TASKLIST, evalharness_running

SETUP = ROOT / "setups/extension-sanity/deepseek-extension-sanity-scheduler.yaml"
ARCHIVE = RUNS / "archive/old"
LOG = queue_dir(RUNS) / "try_real_run.log"
WORKER = [str(MAIN / ".venv/Scripts/python.exe"), str(MAIN / "scripts/scheduler/scheduler.py"), "work"]
IDLE_CHECKS = 3  # between two runs of a chain started by hand, none is running for a moment
IDLE_POLL_SECONDS = 60
POLL_SECONDS = 5
START_MINUTES = 15
TRIALS_MINUTES = 90


@dataclass(frozen=True)
class Check:
    text: str
    ok: bool


def say(text: str) -> None:
    line = f"{datetime.now():%H:%M:%S} {text}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8", newline="\n") as log:
        log.write(line + "\n")


def call(*args: str) -> bool:
    """A scheduler command, as a user calls it; whether it succeeded."""
    command = [sys.executable, str(Path(__file__).with_name("scheduler.py")), *args]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace")
    say(f"> {' '.join(args)}\n{(result.stdout + result.stderr).rstrip()}")
    return result.returncode == 0


def start_worker() -> subprocess.Popen[bytes]:
    with LOG.open("ab") as log:
        return subprocess.Popen(WORKER, stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)


def end_worker(worker: subprocess.Popen[bytes]) -> None:
    # As when its terminal is closed; the tree, since a .venv's python.exe starts the real one.
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(worker.pid)], capture_output=True)
    worker.wait()


def wait_until(what: str, minutes: float, reached: Callable[[State], bool]) -> State:
    say(f"waiting until {what}")
    deadline = time.monotonic() + minutes * 60
    while time.monotonic() < deadline:
        state = load(RUNS)
        if reached(state):
            return state
        time.sleep(POLL_SECONDS)
    raise TimeoutError(f"not within {minutes} minutes: {what}")


def item_of(state: State, item_id: int) -> Item:
    items = [*state.queued, *state.finished, *([state.running] if state.running else [])]
    return next(item for item in items if item.id == item_id)


def containers(item: Item) -> int:
    """Running containers of the item's run."""
    if item.run_dir is None:
        return 0
    attempts = {path.name for path in (RUNS / item.run_dir).glob("trials/*/attempt-*")}
    listing = [*DOCKER, "ps", "--format", '{{.Label "com.docker.compose.project"}}']
    projects = subprocess.run(listing, capture_output=True, encoding="utf-8", check=True).stdout.split()
    return sum(project.split("__")[0] in attempts for project in projects)


def outcomes(item: Item) -> dict[str, int]:
    """The finished trials, with the time of each outcome: a trial that ran again would have a newer one."""
    return {trial.name: (trial / "outcome.json").stat().st_mtime_ns for trial in finished_trials(RUNS, item)}


def ended_early(run: int, trials_before: dict[str, int], how: str) -> list[Check]:
    state = load(RUNS)
    now = outcomes(item_of(state, run))
    return [
        Check(f"{how}: the queue is paused and the run is first", bool(state.paused) and state.queued[0].id == run),
        Check(f"{how}: no container of the run is left", containers(item_of(state, run)) == 0),
        Check(f"{how}: no evalharness process is left", not evalharness_running(TASKLIST)),
        Check(f"{how}: finished trials are unchanged", trials_before.items() <= now.items()),
    ]


def try_commands(run: int, hello: int, extra: int, workers: list[subprocess.Popen[bytes]]) -> list[Check]:
    checks = [
        Check("add a setup", call("add", str(SETUP))),
        Check("add a command", call("add", "--name", "hello", "--hours", "0.1", "--", "cmd", "/c", "echo hello")),
        Check("add another command", call("add", "--name", "extra", "--", "cmd", "/c", "echo extra")),
        Check("move", call("move", str(extra), "1") and [i.id for i in load(RUNS).queued] == [extra, run, hello]),
        Check("remove", call("remove", str(extra)) and [i.id for i in load(RUNS).queued] == [run, hello]),
    ]

    workers.append(start_worker())
    wait_until("the run has containers", START_MINUTES, lambda s: bool(s.running and containers(s.running)))
    checks.append(Check("move of the running item is refused", not call("move", str(run), "2")))
    checks.append(Check("remove of the running item is refused", not call("remove", str(run))))

    end_worker(workers[-1])
    time.sleep(2 * POLL_SECONDS)
    checks.append(Check("the run goes on without a worker", is_locked(queue_dir(RUNS) / f"{run}.lock")))
    workers.append(start_worker())

    wait_until(
        "a trial is finished and another one runs",
        TRIALS_MINUTES,
        lambda s: s.running is None or bool(finished_trials(RUNS, s.running) and containers(s.running)),
    )
    before = outcomes(item_of(load(RUNS), run))
    began = time.monotonic()
    checks.append(Check("stop", call("stop")))
    say(f"stop took {time.monotonic() - began:.0f} s")
    checks += ended_early(run, before, "stop")
    run_dir = item_of(load(RUNS), run).run_dir

    checks.append(Check("resume", call("resume")))
    wait_until("the resumed run has containers", START_MINUTES, lambda s: bool(s.running and containers(s.running)))
    before = outcomes(item_of(load(RUNS), run))
    checks.append(Check("kill", call("kill")))
    checks += ended_early(run, before, "kill")

    checks.append(Check("move the killed run", call("move", str(run), "2") and call("resume")))
    state = wait_until("both items are finished", TRIALS_MINUTES, lambda s: len(ours(s.finished, run)) == 2)
    item = item_of(state, run)
    say(f"endpoint answers: {', '.join(item.endpoint_files)}")
    return checks + [
        Check("the command ran before the moved run", [i.id for i in ours(state.finished, run)] == [hello, run]),
        Check("both ended with exit code 0", all(i.exit_code == 0 for i in ours(state.finished, run))),
        Check("the run continued in the same run dir", item.run_dir == run_dir),
        Check("every trial has an outcome", len(finished_trials(RUNS, item)) == item.trials),
        Check("finished trials did not run again", before.items() <= outcomes(item).items()),
        Check("the endpoint's answers are saved", len(item.endpoint_files) >= 2),
    ]


def ours(items: tuple[Item, ...], first_id: int) -> list[Item]:
    return [item for item in items if first_id <= item.id < first_id + 3]


def clean_up(first_id: int, workers: list[subprocess.Popen[bytes]]) -> list[Check]:
    """Leave the queue as it was, also after a failure or Ctrl-C, and move the run to the archive."""
    for worker in workers:
        end_worker(worker)
    state = load(RUNS)
    if state.running is not None and ours((state.running,), first_id):
        call("kill")
        state = load(RUNS)
    items = ours((*state.queued, *state.finished), first_id)
    requeued = [call("requeue", str(item.id)) for item in ours(state.finished, first_id)]
    removed = [call("remove", str(item.id)) for item in items]
    if load(RUNS).paused:
        call("resume")
    checks = [Check("requeue and remove finished items", all(requeued) and all(removed))]
    for run_dir in {item.run_dir for item in items if item.run_dir is not None}:
        ARCHIVE.mkdir(parents=True, exist_ok=True)
        shutil.move(RUNS / run_dir, ARCHIVE / run_dir)
        say(f"results moved to {ARCHIVE / run_dir}")
    return checks


def main() -> int:
    if not Path(WORKER[1]).is_file():
        raise SystemExit(f"{WORKER[1]} is missing: merge the scheduler into main first")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    say("waiting until no EvalHarness runs")
    idle = 0
    while idle < IDLE_CHECKS:
        idle = 0 if evalharness_running(TASKLIST) else idle + 1
        time.sleep(IDLE_POLL_SECONDS)
    state = load(RUNS)
    if state.running or state.queued or state.paused or is_locked(queue_dir(RUNS) / "worker.lock"):
        raise SystemExit("the queue must be empty and no worker running: this check stops and kills what runs")
    run = state.next_id
    workers: list[subprocess.Popen[bytes]] = []
    checks: list[Check] = []
    try:
        checks += try_commands(run, run + 1, run + 2, workers)
    except (Exception, KeyboardInterrupt) as exc:
        checks.append(Check(f"broke off: {type(exc).__name__}: {exc}", False))
    checks += clean_up(run, workers)
    failed = [check for check in checks if not check.ok]
    say("\n".join(["RESULT", *(f"{'ok    ' if check.ok else 'FAILED'} {check.text}" for check in checks)]))
    say(f"{len(checks) - len(failed)} of {len(checks)} checks passed; everything above is in {LOG}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
