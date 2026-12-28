"""Holds one scheduler item: starts it, passes a stop on as Ctrl-C and writes its exit code."""

# SCHED-19: later versions of the scheduler manage items started by this one, through these files only. A change of
# their names or meaning needs a frozen copy of the old holder in tests/, as tests/scheduler_v1/.
#   <id>.lock  locked as long as the holder lives
#   <id>.pid   the holder's process id; the item's processes end with it
#   <id>.stop  created by `stop`
#   <id>.exit  {"code": int, "stopped": bool}, written before the lock is released

import argparse
import ctypes
import json
import msvcrt
import os
import signal
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

POLL_SECONDS = 0.5
# A Ctrl-C sent while a process still starts is lost, and a second one could interrupt Harbor's cleanup.
SECONDS_BEFORE_CTRL_C = 3
JOB_LIMITS_CLASS = 9  # JobObjectExtendedLimitInformation
JOB_LIMITS_SIZE = 144  # of the 64-bit JOBOBJECT_EXTENDED_LIMIT_INFORMATION
LIMIT_FLAGS_OFFSET = 16
KILL_ON_JOB_CLOSE = 0x2000


def write_text(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def end_children_with_this_process() -> bool:
    """SCHED-30: join a Windows job that kills everything in it once its last handle closes. This process has the only
    handle and never closes it, so that happens when it ends, however it ends. Children join the job by themselves."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_char_p, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = kernel32.CreateJobObjectW(None, None)
    limits = bytearray(JOB_LIMITS_SIZE)
    limits[LIMIT_FLAGS_OFFSET : LIMIT_FLAGS_OFFSET + 4] = KILL_ON_JOB_CLOSE.to_bytes(4, "little")
    return bool(
        kernel32.SetInformationJobObject(job, JOB_LIMITS_CLASS, bytes(limits), JOB_LIMITS_SIZE)
        and kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess())
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path, help="runs/queue/<id>, the start of this item's file names")
    parser.add_argument("log", type=Path)
    parser.add_argument("cwd", type=Path)
    parser.add_argument("kill_seconds", type=float)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    stop_file = args.base.with_suffix(".stop")

    lock = args.base.with_suffix(".lock").open("a+b")
    lock.seek(0)
    msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)  # tries for 10 seconds; Windows releases it when this process ends
    write_text(args.base.with_suffix(".pid"), str(os.getpid()))
    # Its console holds only this process and the item, so the Ctrl-C below reaches nothing else. A process can
    # inherit "ignore Ctrl-C" from the one that started it and would pass it on to the item.
    ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
    signal.signal(signal.SIGINT, lambda *_: None)
    # `uv run` sets VIRTUAL_ENV to the scheduler's own environment; the item has another one.
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"} | {"PYTHONUNBUFFERED": "1"}
    stopped_at = None
    started_at = time.monotonic()
    with args.log.open("a", encoding="utf-8", newline="\n") as log:
        if not end_children_with_this_process():
            log.write("scheduler: no Windows job, so processes the item leaves behind are not ended with it\n")
            log.flush()
        try:
            item = subprocess.Popen(
                args.command, cwd=args.cwd, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT
            )
        except OSError as exc:
            log.write(f"scheduler: can't start {args.command[0]} in {args.cwd}: {exc}\n")
            item = None
        while item is not None and item.poll() is None:
            old_enough = time.monotonic() - started_at > SECONDS_BEFORE_CTRL_C
            if stopped_at is None and old_enough and stop_file.exists():
                stopped_at = time.monotonic()
                os.kill(0, signal.CTRL_C_EVENT)  # SCHED-11: to the whole console
            elif stopped_at is not None and time.monotonic() - stopped_at > args.kill_seconds:
                log.write("scheduler: still running after the stop, killed\n")
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(item.pid)], capture_output=True)
            time.sleep(POLL_SECONDS)
    code = item.returncode if item is not None else 127
    write_text(args.base.with_suffix(".exit"), json.dumps({"code": code, "stopped": stopped_at is not None}))


if __name__ == "__main__":
    main()
