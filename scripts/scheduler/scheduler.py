"""One queue for EvalHarness runs and local commands, one item at a time (specs/09-scheduler.md)."""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from endpoint import fetch_answer
from estimate import earlier_minutes, error_count, finished_trials, hours_left
from state import (
    STOPPED,
    Ended,
    Item,
    State,
    add,
    is_locked,
    live_holders,
    load,
    move,
    queue_dir,
    requeue,
    take,
    try_lock,
    update,
)
from step import DOCKER, finish, how_ended, item_file, step

ROOT = Path(__file__).resolve().parents[2]
# In a worktree runs/ is a link to the main checkout's, so every checkout has the same queue (SCHED-1).
RUNS = (ROOT / "runs").resolve()
MAIN = RUNS.parent
PYTHON = ["uv", "run", "--no-sync", "python"]
STEP_SECONDS = 5
KILL_WAIT_SECONDS = 15
STEP_TIMEOUT_SECONDS = 300
FINISHED_SHOWN = 5
# SCHED-3: runs in the setup's checkout, whose EvalHarness may know other keys than this one.
READ_SETUP = """
import json, sys
from pathlib import Path
from evalharness import EvalHarnessError
from evalharness.dataset import read_split
from evalharness.run_setup import load_setup
try:
    setup = load_setup(Path(sys.argv[1]))
    tasks = getattr(read_split(Path("datasets") / setup.dataset), setup.split)
except EvalHarnessError as exc:
    sys.exit(f"error: {exc}")
print(json.dumps({"name": setup.name, "dataset": setup.dataset, "model": setup.model.id, "tasks": sorted(tasks),
                  "repetitions": setup.repetitions, "concurrency": setup.concurrency}))
"""


def checkout_of(path: Path) -> Path:
    for folder in (path, *path.parents):
        if (folder / "pyproject.toml").is_file():
            return folder
    raise SystemExit(f"{path} is in no checkout of EvalHarness")


def forward(argv: list[str]) -> int:
    """SCHED-29: the main checkout's scheduler and Python do the work, for this folder."""
    python = MAIN / ".venv/Scripts/python.exe"
    script = MAIN / "scripts/scheduler/scheduler.py"
    for path in (python, script):
        if not path.is_file():
            raise SystemExit(f"{path} is missing: the main checkout's scheduler manages the queue")
    return subprocess.run([str(python), str(script), *argv]).returncode


def run_item(runs: Path, target: Path, python: list[str]) -> Item:
    # Not resolved: through a worktree's runs/ link, a run dir still belongs to that worktree.
    path = Path(os.path.abspath(target))
    if not path.exists():
        raise SystemExit(f"{target} doesn't exist")
    checkout = checkout_of(path)
    if (checkout / "runs").resolve() != runs:
        raise SystemExit(f"{checkout} has its own runs/, not this queue's")
    setup_file = path / "setup.yaml" if path.is_dir() else path
    command = [*python, "-c", READ_SETUP, str(setup_file)]
    result = subprocess.run(command, cwd=checkout, capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise SystemExit(result.stderr.strip())
    setup = json.loads(result.stdout)
    return Item(
        id=0,
        name=setup["name"],
        folder=str(checkout),
        target=path.relative_to(checkout).as_posix(),
        model=setup["model"],
        tasks=tuple(setup["tasks"]),
        repetitions=setup["repetitions"],
        concurrency=setup["concurrency"],
        task_minutes=earlier_minutes(runs, setup["dataset"], setup["model"]),
        run_dir=path.resolve().relative_to(runs).as_posix() if path.is_dir() else None,
    )


def command_item(name: str | None, hours: float | None, command: list[str], cwd: Path) -> Item:
    if name is None or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
        raise SystemExit("a command needs --name, of letters, digits, dots, dashes and underscores")
    return Item(id=0, name=name, folder=str(cwd), command=tuple(command), hours=hours)


def stop(runs: Path, fetch: Callable[[Path], bytes] = fetch_answer, docker: list[str] = DOCKER) -> None:
    """SCHED-11, 13. Works without a worker too: the item's holder does the stopping."""
    item = load(runs).running
    if item is None:
        raise SystemExit("nothing is running")
    update(runs, lambda state: replace(state, paused=STOPPED))
    item_file(runs, item, ".stop").touch()
    print(f"stopping #{item.id} {item.name}, at most 5 minutes ... (`kill` ends it at once)", flush=True)
    ended = how_ended(runs, item)
    while ended is None:
        time.sleep(0.5)
        ended = how_ended(runs, item)
    finish(runs, item, ended, fetch, docker)


def kill(runs: Path, fetch: Callable[[Path], bytes] = fetch_answer, docker: list[str] = DOCKER) -> None:
    """SCHED-30: needs only the holder's files, so it works for any version's items and without a readable queue."""
    ids = live_holders(runs)
    for item_id in ids:
        pid_file = queue_dir(runs) / f"{item_id}.pid"
        if not pid_file.is_file():
            raise SystemExit(f"#{item_id} is just starting, try again")
        # The holder is alive, as it has its lock, so no other process can have its id.
        subprocess.run(["taskkill", "/T", "/F", "/PID", pid_file.read_text(encoding="utf-8")], capture_output=True)
        deadline = time.monotonic() + KILL_WAIT_SECONDS
        while is_locked(pid_file.with_suffix(".lock")):
            if time.monotonic() > deadline:
                raise SystemExit(f"#{item_id} is still running, see {pid_file}")
            time.sleep(0.1)
        print(f"#{item_id} killed", flush=True)
    item = load(runs).running
    if item is not None:
        update(runs, lambda state: replace(state, paused=STOPPED))
        finish(runs, item, Ended(None, stopped=True), fetch, docker)
    elif not ids:
        raise SystemExit("nothing is running")
    if any(item is None or item_id != item.id for item_id in ids):
        print("an item outside the queue was killed; if no run is active, remove its containers with")
        print("  uv run --no-sync python scripts/cleanup_docker.py --running")


def resume(state: State) -> State:
    if state.paused is None:
        raise SystemExit("the queue isn't paused")
    return replace(state, paused=None, ask_again=None)


def run_step(main: Path) -> str:
    """SCHED-17, 18: a new process with the code as it is now; its crash is only text here."""
    command = [sys.executable, str(main / "scripts/scheduler/scheduler.py"), "step"]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONUTF8": "1"},
            timeout=STEP_TIMEOUT_SECONDS,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return f"a step took more than {STEP_TIMEOUT_SECONDS} s and was ended"
    return (result.stdout + result.stderr).strip()


def work(runs: Path) -> None:
    lock = try_lock(queue_dir(runs) / "worker.lock")
    if lock is None:
        raise SystemExit("a worker is already running")  # SCHED-7
    print("worker started; Ctrl-C ends only the worker, a running item goes on", flush=True)
    last = ""
    while True:
        output = run_step(runs.parent)
        if output and output != last:  # the same error or wait comes every few seconds
            print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {output}", flush=True)
        last = output or last
        time.sleep(STEP_SECONDS)


def hours_text(hours: float | None) -> str:
    return "?" if hours is None else f"{hours:.1f} h"


def line(runs: Path, item: Item) -> str:
    trials = f"{len(finished_trials(runs, item))}/{item.trials} trials" if item.target else "command"
    errors = error_count(runs, item)
    notes = [f"{errors} error"] if errors else []
    notes += ["endpoint changed"] if item.endpoint_changes else []
    return f"#{item.id:<4}{item.name:<44}{trials:<17}{', '.join(notes)}"


def list_text(runs: Path, state: State, now: datetime) -> str:
    """SCHED-25"""
    worker = "running" if is_locked(queue_dir(runs) / "worker.lock") else "NOT RUNNING, start it with `work`"
    lines = [f"worker: {worker}"]
    if state.paused:
        lines.append(f"PAUSED: {state.paused}")
    left = [item_id for item_id in live_holders(runs) if state.running is None or item_id != state.running.id]
    lines += [f"#{item_id} STILL RUNS but is not in the queue; `kill` ends it" for item_id in left]
    if state.waiting:
        lines.append(f"waiting: {state.waiting}")
    ends: datetime | None = now
    for position, item in enumerate(([state.running] if state.running else []) + list(state.queued)):
        place = "now" if item is state.running else str(position + (0 if state.running else 1))
        left = hours_left(runs, item, now)
        ends = ends + timedelta(hours=left) if ends is not None and left is not None else None
        end_text = f"ends {ends:%a %d %b %H:%M}" if ends else "ends ?"
        lines.append(f"{place:>4}  {line(runs, item)}  {hours_text(left):>7} left, {end_text}".rstrip())
        lines += [f"          endpoint: {change}" for change in item.endpoint_changes]
    if state.finished:
        lines.append("finished:")
    for item in state.finished[-FINISHED_SHOWN:]:
        result = "done" if item.exit_code == 0 else f"FAILED ({item.exit_code})"
        lines.append(f"      {line(runs, item)}  {result}, took {hours_text(item.spent_minutes / 60)}")
        lines += [f"          endpoint: {change}" for change in item.endpoint_changes]
    return "\n".join(lines)


def main(argv: list[str]) -> None:
    command = argv[argv.index("--") + 1 :] if "--" in argv else []
    parser = argparse.ArgumentParser(prog="scheduler", description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("work", help="keep the queue going until Ctrl-C")
    commands.add_parser("list", help="running item, queue, last finished items")
    add_parser = commands.add_parser("add", help="queue <setup.yaml | run-dir>, or `--name <name> -- <command>`")
    add_parser.add_argument("target", type=Path, nargs="?")
    add_parser.add_argument("--name")
    add_parser.add_argument("--hours", type=float, help="your estimate for a command")
    move_parser = commands.add_parser("move", help="to a position, 1 = next")
    move_parser.add_argument("id", type=int)
    move_parser.add_argument("position", type=int)
    commands.add_parser("remove", help="from the queue; its run dir stays").add_argument("id", type=int)
    commands.add_parser("requeue", help="put a finished item first").add_argument("id", type=int)
    commands.add_parser("stop", help="stop the running item now and pause the queue")
    commands.add_parser("kill", help="end whatever runs at once, if `stop` doesn't work, and pause the queue")
    commands.add_parser("resume", help="continue a paused queue")
    commands.add_parser("step", help="what the worker calls every few seconds")
    args = parser.parse_args(argv[: argv.index("--")] if "--" in argv else argv)

    if args.action == "work":
        work(RUNS)
    elif args.action == "step":
        step(RUNS)
    elif args.action == "stop":
        stop(RUNS)
    elif args.action == "kill":
        kill(RUNS)
    elif args.action == "add":
        if bool(command) == bool(args.target):
            raise SystemExit("add: give either a setup or run dir, or `-- <command>`")
        if command:
            item = command_item(args.name, args.hours, command, Path.cwd())
        else:
            item = run_item(RUNS, args.target, PYTHON)
        update(RUNS, lambda state: add(state, item))
    elif args.action == "move":
        update(RUNS, lambda state: move(state, args.id, args.position))
    elif args.action == "remove":
        update(RUNS, lambda state: take(state, args.id)[1])
    elif args.action == "requeue":
        update(RUNS, lambda state: requeue(state, args.id))
    elif args.action == "resume":
        update(RUNS, resume)
    if args.action not in ("work", "step"):
        print(list_text(RUNS, load(RUNS), datetime.now()))


if __name__ == "__main__":
    try:
        # `step` comes from the main checkout's worker, so it is in the right place already.
        in_main = ROOT == MAIN and Path(sys.prefix).resolve() == (MAIN / ".venv").resolve()
        if sys.argv[1:] != ["step"] and not in_main:
            sys.exit(forward(sys.argv[1:]))
        main(sys.argv[1:])
    except KeyboardInterrupt:
        sys.exit(130)
