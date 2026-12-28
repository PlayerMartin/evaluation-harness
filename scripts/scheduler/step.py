"""One step of the scheduler: settle the running item if it ended, else start the next one if it may start."""

import json
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from endpoint import deployments, fetch_answer, save_answer, wrong_checkpoint
from state import (
    Ended,
    Item,
    State,
    change_item,
    is_locked,
    live_holders,
    load,
    now_text,
    queue_dir,
    settle,
    start_first,
    update,
)

EVALHARNESS = ["uv", "run", "--no-sync", "evalharness"]  # SCHED-8: no `uv sync`
TASKLIST = ["tasklist", "/FI", "IMAGENAME eq evalharness.exe", "/NH"]
DOCKER = ["docker"]
HOLDER = Path(__file__).resolve().with_name("holder.py")
HOLDER_START_SECONDS = 30
KILL_SECONDS = 300
ASK_AGAIN = timedelta(minutes=5)
LOOK_AGAIN = timedelta(seconds=60)  # SCHED-8
BETWEEN_CHECKS_SECONDS = 5


def item_file(runs: Path, item: Item, suffix: str) -> Path:
    return queue_dir(runs) / f"{item.id}{suffix}"


def log_file(runs: Path, item: Item) -> Path:
    return queue_dir(runs) / f"{item.id}-{item.name}.log"


def how_ended(runs: Path, item: Item) -> Ended | None:
    """None while the item runs."""
    exit_file = item_file(runs, item, ".exit")
    # The lock first: a holder writes the exit code before it lets go of the lock.
    if is_locked(item_file(runs, item, ".lock")):
        return None
    if exit_file.exists():
        data = json.loads(exit_file.read_text(encoding="utf-8"))
        return Ended(data["code"], data["stopped"])
    assert item.started is not None
    just_started = datetime.now() - datetime.fromisoformat(item.started) < timedelta(seconds=HOLDER_START_SECONDS)
    return None if just_started else Ended(None)


def find_run_dir(runs: Path, item: Item) -> str | None:
    """The run dir EvalHarness made for the item's setup since its start (SETUP-5)."""
    assert item.started is not None
    since = datetime.fromisoformat(item.started)
    found = []
    for path in runs.glob(f"{item.name}-*"):
        stamp = re.fullmatch(re.escape(item.name) + r"-(\d{8}-\d{6})", path.name)
        if stamp and datetime.strptime(stamp.group(1), "%Y%m%d-%H%M%S") >= since:
            found.append(path.name)
    return min(found, default=None)


def remember_run_dir(runs: Path, item: Item) -> None:
    """SCHED-14"""
    if item.target is None or item.run_dir is not None:
        return
    run_dir = find_run_dir(runs, item)
    if run_dir is not None:
        update(runs, lambda state: change_item(state, item.id, lambda i: replace(i, run_dir=run_dir)))


def remove_containers(runs: Path, item: Item, docker: list[str]) -> None:
    """SCHED-31: Docker's containers are not processes of the item, so they outlive a killed one."""
    if item.run_dir is None:
        return
    attempts = {path.name for path in (runs / item.run_dir).glob("trials/*/attempt-*")}
    listing = [*docker, "ps", "-a", "--filter", "label=com.docker.compose.project"]
    listing += ["--format", '{{.ID}} {{.Label "com.docker.compose.project"}}']
    try:
        lines = subprocess.run(listing, capture_output=True, encoding="utf-8", check=True).stdout.splitlines()
        # The attempt dir names the Compose projects (EXEC-17), "<attempt>__env" and "<attempt>__verifier__<x>".
        left = [line.split()[0] for line in lines if line.split()[1].split("__")[0] in attempts]
        if left:
            subprocess.run([*docker, "rm", "--force", *left], capture_output=True, check=True)
            print(f"removed {len(left)} containers #{item.id} left behind")
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"containers of #{item.id} may be left, Docker failed: {exc}")


def finish(runs: Path, item: Item, ended: Ended, fetch: Callable[[Path], bytes], docker: list[str]) -> None:
    remember_run_dir(runs, item)
    settled_here = False

    def change(state: State) -> State:
        nonlocal settled_here
        # `stop` and a step can both see the end; the second one finds the item settled.
        settled_here = state.running is not None and state.running.id == item.id
        return settle(state, ended, now_text()) if settled_here else state

    state = update(runs, change)
    if not settled_here:
        return
    for ended_item in (*state.queued, *state.finished):
        if ended_item.id == item.id:
            remove_containers(runs, ended_item, docker)
    how = "stopped" if ended.stopped else "lost" if ended.code is None else f"ended with exit code {ended.code}"
    print(f"#{item.id} {item.name} {how}")
    if state.paused is not None:
        print(f"queue paused: {state.paused}")
    if item.target is None:
        return
    try:  # SCHED-24: after an item, a missing answer is only noted
        name, changes = save_answer(queue_dir(runs) / "endpoint", fetch(runs.parent / ".env"))
    except (OSError, ValueError, KeyError) as exc:
        name, changes = "", [f"no answer from the endpoint after the item: {exc}"]
    update(runs, lambda state: change_item(state, item.id, lambda i: with_endpoint(i, name, changes)))
    print_changes(changes)


def with_endpoint(item: Item, name: str, changes: list[str]) -> Item:
    files = (*item.endpoint_files, name) if name else item.endpoint_files
    return replace(item, endpoint_files=files, endpoint_changes=(*item.endpoint_changes, *changes))


def print_changes(changes: list[str]) -> None:
    for change in changes:
        print(f"endpoint: {change}")


def evalharness_running(tasklist: list[str]) -> bool:
    output = subprocess.run(tasklist, capture_output=True, text=True, check=True).stdout
    return "evalharness.exe" in output


def started_by_hand(tasklist: list[str], between_checks: float) -> bool:
    # Twice: between two runs of a chain started by hand, none is running for a second.
    if evalharness_running(tasklist):
        return True
    time.sleep(between_checks)
    return evalharness_running(tasklist)


def wait(runs: Path, reason: str, ask_again: datetime | None = None) -> None:
    time_text = ask_again.isoformat(timespec="seconds") if ask_again else None
    update(runs, lambda state: replace(state, waiting=reason, ask_again=time_text))
    print(f"waiting: {reason}")


def endpoint_allows(runs: Path, item: Item, fetch: Callable[[Path], bytes]) -> bool:
    """SCHED-21 to 24, before an EvalHarness item."""
    try:
        answer = fetch(runs.parent / ".env")
        served = deployments(answer)
    except (OSError, ValueError, KeyError) as exc:
        wait(runs, f"no answer from the endpoint: {exc}", datetime.now() + ASK_AGAIN)
        return False
    name, changes = save_answer(queue_dir(runs) / "endpoint", answer)
    update(runs, lambda state: change_item(state, item.id, lambda i: with_endpoint(i, name, changes)))
    print_changes(changes)
    if item.model not in served:
        wait(runs, f"the endpoint doesn't serve {item.model}", datetime.now() + ASK_AGAIN)
        return False
    reason = wrong_checkpoint(served, item.model)
    if reason is not None:
        update(runs, lambda state: replace(state, paused=reason, waiting=None))
        print(f"queue paused: {reason}")
        return False
    return True


def item_command(item: Item, evalharness: list[str]) -> list[str]:
    if item.target is None:
        return list(item.command)
    return [*evalharness, "run", f"runs/{item.run_dir}" if item.run_dir else item.target]


def start(runs: Path, item: Item, evalharness: list[str]) -> None:
    for suffix in (".exit", ".stop", ".pid"):
        item_file(runs, item, suffix).unlink(missing_ok=True)

    def change(state: State) -> State:
        # The queue may have changed while the endpoint was asked.
        if state.paused or state.running or not state.queued or state.queued[0].id != item.id:
            return state
        return start_first(state, now_text())

    # Recorded before the start: a crash in between loses the item to SCHED-15, but never starts it twice.
    state = update(runs, change)
    if state.running is None or state.running.id != item.id:
        return
    command = item_command(state.running, evalharness)
    base = queue_dir(runs) / str(item.id)
    arguments = [str(base), str(log_file(runs, item)), item.folder, str(KILL_SECONDS), *command]
    # SCHED-16: a console of its own, so the item outlives this step, the worker and its terminal.
    subprocess.Popen(
        [sys.executable, str(HOLDER), *arguments],
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    print(f"#{item.id} {item.name} started")


def step(
    runs: Path,
    evalharness: list[str] = EVALHARNESS,
    tasklist: list[str] = TASKLIST,
    fetch: Callable[[Path], bytes] = fetch_answer,
    docker: list[str] = DOCKER,
    between_checks: float = BETWEEN_CHECKS_SECONDS,
) -> None:
    state = load(runs)
    if state.running is not None:
        remember_run_dir(runs, state.running)
        ended = how_ended(runs, state.running)
        if ended is not None:
            finish(runs, state.running, ended, fetch, docker)
        return
    if state.paused or not state.queued:
        return
    if state.ask_again and datetime.now() < datetime.fromisoformat(state.ask_again):
        return
    item = state.queued[0]
    left = live_holders(runs)
    if left:  # SCHED-32
        wait(runs, f"#{left[0]} still runs but is not in the queue; `kill` ends it")
        return
    if started_by_hand(tasklist, between_checks):
        wait(runs, "an EvalHarness started outside the scheduler is running", datetime.now() + LOOK_AGAIN)
        return
    if item.target is not None and not endpoint_allows(runs, item, fetch):
        return
    start(runs, item, evalharness)
