"""The scheduler's queue file: what an item is, and every change to the queue."""

import json
import msvcrt
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO

FORMAT = 1  # SCHED-19: raise it, and convert older files in `load`, when old code couldn't read the file any more
QUICK_FAILURE_MINUTES = 1
STOPPED = "stopped by hand"


@dataclass(frozen=True)
class Item:
    """One entry of the queue: a run setup or run dir (`target`), or a `command`."""

    id: int
    name: str
    folder: str  # where it runs; for a run the checkout
    command: tuple[str, ...] = ()
    hours: float | None = None
    target: str | None = None  # relative to the folder
    model: str = ""
    tasks: tuple[str, ...] = ()
    repetitions: int = 0
    concurrency: int = 1
    task_minutes: dict[str, float] = field(default_factory=dict)  # SCHED-26, from earlier runs
    run_dir: str | None = None  # relative to runs/; SCHED-14
    started: str | None = None
    spent_minutes: float = 0  # over all starts
    exit_code: int | None = None
    failed_quickly: bool = False
    endpoint_files: tuple[str, ...] = ()
    endpoint_changes: tuple[str, ...] = ()

    @property
    def trials(self) -> int:
        return len(self.tasks) * self.repetitions


@dataclass(frozen=True)
class State:
    next_id: int = 1
    paused: str | None = None  # the reason
    waiting: str | None = None  # the reason
    ask_again: str | None = None  # SCHED-8, 24: not before this time
    running: Item | None = None
    queued: tuple[Item, ...] = ()
    finished: tuple[Item, ...] = ()


@dataclass(frozen=True)
class Ended:
    """How a running item ended; `code` is None if its holder is gone without an exit code (SCHED-15)."""

    code: int | None
    stopped: bool = False


def queue_dir(runs: Path) -> Path:
    return runs / "queue"


def now_text() -> str:
    return datetime.now().isoformat(timespec="seconds")


def try_lock(path: Path) -> BinaryIO | None:
    """Lock a file until the handle is closed or its process ends, whatever the reason; None if someone has it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b")
    handle.seek(0)
    try:
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        handle.close()
        return None
    return handle


def wait_for_lock(path: Path) -> BinaryIO:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b")
    handle.seek(0)
    try:
        msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)  # tries for 10 seconds
    except OSError:
        handle.close()
        raise SystemExit(f"{path} is locked by another process") from None
    return handle


def unlock(handle: BinaryIO) -> None:
    handle.seek(0)
    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    handle.close()


def is_locked(path: Path) -> bool:
    handle = try_lock(path)
    if handle is None:
        return True
    unlock(handle)
    return False


def live_holders(runs: Path) -> list[int]:
    """Ids of the items that run, whatever queue.json says."""
    locks = [path for path in queue_dir(runs).glob("*.lock") if path.stem.isdigit()]
    return sorted(int(path.stem) for path in locks if is_locked(path))


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def read_item(data: dict[str, Any]) -> Item:
    # SCHED-19: a field this version doesn't know, from a newer one that was taken back, is left out.
    known = {entry.name for entry in fields(Item)}
    values: dict[str, Any] = {
        key: tuple(value) if isinstance(value, list) else value for key, value in data.items() if key in known
    }
    return Item(**values)


def load(runs: Path) -> State:
    path = runs / "queue.json"
    if not path.exists():
        return State()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        version = data.pop("format")
        # SCHED-19: a file this code doesn't understand is never overwritten.
        if version != FORMAT:
            raise SystemExit(f"{path} has format {version}, this scheduler reads {FORMAT}; nothing was changed")
        return State(
            next_id=data["next_id"],
            paused=data["paused"],
            waiting=data["waiting"],
            ask_again=data["ask_again"],
            running=read_item(data["running"]) if data["running"] else None,
            queued=tuple(read_item(item) for item in data["queued"]),
            finished=tuple(read_item(item) for item in data["finished"]),
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SystemExit(f"{path} can't be read ({type(exc).__name__}: {exc}); nothing was changed") from exc


def update(runs: Path, change: Callable[[State], State]) -> State:
    """SCHED-1: read, change and write the queue as one step, so two commands at once never lose a change."""
    handle = wait_for_lock(queue_dir(runs) / "queue.lock")
    try:
        state = change(load(runs))
        write_text(runs / "queue.json", json.dumps({"format": FORMAT, **asdict(state)}, indent=2) + "\n")
        return state
    finally:
        unlock(handle)


def add(state: State, item: Item) -> State:
    return replace(state, next_id=state.next_id + 1, queued=(*state.queued, replace(item, id=state.next_id)))


def take(state: State, item_id: int) -> tuple[Item, State]:
    """A queued item, and the queue without it."""
    if state.running is not None and state.running.id == item_id:
        raise SystemExit(f"#{item_id} is running; `stop` it first")  # SCHED-5
    for item in state.queued:
        if item.id == item_id:
            return item, replace(state, queued=tuple(i for i in state.queued if i.id != item_id))
    raise SystemExit(f"#{item_id} is not in the queue")


def move(state: State, item_id: int, position: int) -> State:
    item, rest = take(state, item_id)
    if not 1 <= position <= len(state.queued):
        raise SystemExit(f"position must be 1 to {len(state.queued)}")
    index = position - 1
    return replace(rest, queued=(*rest.queued[:index], item, *rest.queued[index:]))


def requeue(state: State, item_id: int) -> State:
    """SCHED-6"""
    for item in state.finished:
        if item.id == item_id:
            finished = tuple(i for i in state.finished if i.id != item_id)
            again = replace(item, exit_code=None, failed_quickly=False)
            return replace(state, finished=finished, queued=(again, *state.queued))
    raise SystemExit(f"#{item_id} is not a finished item")


def start_first(state: State, time: str) -> State:
    first = replace(state.queued[0], started=time)
    return replace(state, running=first, queued=state.queued[1:], waiting=None, ask_again=None)


def settle(state: State, ended: Ended, time: str) -> State:
    """The running item ended: back to the front if it was stopped or lost, else to the finished ones."""
    item = state.running
    assert item is not None and item.started is not None
    minutes = (datetime.fromisoformat(time) - datetime.fromisoformat(item.started)).total_seconds() / 60
    item = replace(item, started=None, spent_minutes=item.spent_minutes + minutes)
    state = replace(state, running=None)
    if ended.stopped or ended.code is None:  # SCHED-13, SCHED-15
        state = replace(state, queued=(item, *state.queued))
        if not ended.stopped and minutes < QUICK_FAILURE_MINUTES:  # e.g. a holder that crashes at every start
            return replace(state, paused=f"#{item.id} was lost within a minute of its start")
        return state
    quick = ended.code != 0 and minutes < QUICK_FAILURE_MINUTES
    before = state.finished[-1] if state.finished else None
    state = replace(state, finished=(*state.finished, replace(item, exit_code=ended.code, failed_quickly=quick)))
    if quick and before is not None and before.failed_quickly:  # SCHED-9
        return replace(state, paused=f"#{before.id} and #{item.id} both failed within a minute, see their logs")
    return state


def change_item(state: State, item_id: int, change: Callable[[Item], Item]) -> State:
    """Change an item wherever it is now."""
    running = change(state.running) if state.running is not None and state.running.id == item_id else state.running
    queued = tuple(change(item) if item.id == item_id else item for item in state.queued)
    finished = tuple(change(item) if item.id == item_id else item for item in state.finished)
    return replace(state, running=running, queued=queued, finished=finished)
