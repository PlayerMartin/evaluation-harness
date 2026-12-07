"""Print a JSON snapshot of a run's live trials and an ETA, for an LLM or a human to analyze."""

import io
import json
import statistics
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

# Docker command as a parameter so it can be substituted, per AGENTS.md
DOCKER = ["docker"]
REPO = Path(__file__).resolve().parent.parent
RUNS_DIR = REPO / "runs"
SESSION_GLOB = "/logs/agent/sessions/*.jsonl"
MIN_REMAINING_MINUTES = 5
TAIL_LINES = 5
LINE_CHARS = 300


def run_dirs(runs_dir: Path) -> list[Path]:
    return [p for p in runs_dir.iterdir() if (p / "trials").is_dir()]


def attempt_number(attempt: Path) -> int:
    return int(attempt.name.split("-")[1])


def latest_attempts(trials_dir: Path) -> list[Path]:
    # Only the newest attempt of each task counts; older attempts were superseded by a resume.
    latest = []
    for task_dir in sorted(p for p in trials_dir.iterdir() if p.is_dir()):
        attempts = sorted(task_dir.glob("attempt-*"), key=attempt_number)
        if attempts:
            latest.append(attempts[-1])
    return latest


def crashed(attempt: Path) -> bool:
    # Harbor prints a traceback and exits without result.json when it fails before the trial ran.
    harbor_log = attempt / "harbor.log"
    return harbor_log.exists() and "Traceback (most recent call last)" in harbor_log.read_text(
        encoding="utf-8", errors="replace"
    )


def unfinished_attempts(trials_dir: Path) -> list[Path]:
    # Running or stalled: no outcome for the trial yet, no result.json and no Harbor crash. A crashed attempt of a
    # trial without an outcome only waits for its re-run.
    return [
        a
        for a in latest_attempts(trials_dir)
        if not (a.parent / "outcome.json").exists() and not (a / "result.json").exists() and not crashed(a)
    ]


def finished_trials(trials_dir: Path) -> int:
    return sum(1 for p in trials_dir.glob("*/outcome.json"))


def has_container(attempt: Path, containers: dict[str, str]) -> bool:
    return any(name.startswith(f"{attempt.name}__") for name in containers)


def default_run_dir(runs_dir: Path, containers: dict[str, str]) -> tuple[Path, str]:
    # Prefer a run with a live trial whose containers are up; old unfinished attempts of dead runs have none.
    running = [
        run
        for run in run_dirs(runs_dir)
        if any(has_container(a, containers) for a in unfinished_attempts(run / "trials"))
    ]
    if running:
        return max(running, key=lambda run: (run / "trials").stat().st_mtime), "running"
    latest = max(run_dirs(runs_dir), key=lambda run: (run / "trials").stat().st_mtime)
    return latest, "latest"


def last_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    lines = [line for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    return [line[:LINE_CHARS] for line in lines[-TAIL_LINES:]]


def docker_ps() -> dict[str, str]:
    # Container name -> status; empty when Docker is unreachable.
    try:
        output = subprocess.run(
            [*DOCKER, "ps", "--format", "{{.Names}}\t{{.Status}}"],
            capture_output=True,
            encoding="utf-8",
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return {}
    pairs = (line.split("\t", 1) for line in output.splitlines() if "\t" in line)
    return {name: status for name, status in pairs}


def container_session_lines(container: str) -> list[str] | None:
    # Live sessions are written inside the agent container; the host copy only appears when the trial ends.
    try:
        output = subprocess.run(
            [*DOCKER, "exec", container, "sh", "-c", f"cat {SESSION_GLOB}"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return output.splitlines()


def host_session_lines(attempt: Path) -> list[str]:
    # Finished attempts keep pi-session.jsonl at the top; running ones may have agent/sessions files.
    files = sorted((attempt / "agent" / "sessions").glob("*.jsonl"))
    if (attempt / "pi-session.jsonl").exists():
        files.append(attempt / "pi-session.jsonl")
    return [line for f in files for line in f.read_text(encoding="utf-8", errors="replace").splitlines()]


def session_entries(lines: list[str]) -> list[dict[str, Any]]:
    return [json.loads(line) for line in lines if line.strip()]


def session_times(entries: list[dict[str, Any]]) -> list[datetime]:
    return [datetime.fromisoformat(str(e["timestamp"]).replace("Z", "+00:00")) for e in entries if "timestamp" in e]


def agent_minutes(entries: list[dict[str, Any]]) -> float:
    # Elapsed agent time from the session's own timestamps, so the host clock is never used.
    times = session_times(entries)
    return round((max(times) - min(times)).total_seconds() / 60, 1) if times else 0.0


def assistant_messages(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    messages = [entry.get("message", {}) for entry in entries]
    return [m for m in messages if m.get("role") == "assistant"]


def usage_totals(messages: list[dict[str, Any]]) -> dict[str, int]:
    totals = {"assistant_turns": len(messages), "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0}
    for message in messages:
        usage = message.get("usage", {})
        totals["input_tokens"] += usage.get("input", 0)
        totals["output_tokens"] += usage.get("output", 0)
        totals["cache_read_tokens"] += usage.get("cacheRead", 0)
    return totals


def last_assistant_text(messages: list[dict[str, Any]]) -> str:
    # The last assistant message's text blocks, cut short for the report.
    if not messages:
        return ""
    content = messages[-1].get("content", "")
    if isinstance(content, str):
        return content[:LINE_CHARS]
    texts = [block.get("text", "") for block in content if block.get("type") == "text"]
    return " ".join(texts)[:LINE_CHARS]


def trial_snapshot(attempt: Path, containers: dict[str, str]) -> dict[str, Any]:
    env_container = f"{attempt.name}__env-main-1"
    lines = container_session_lines(env_container) if env_container in containers else None
    session_source = "container"
    if lines is None:
        lines = host_session_lines(attempt)
        session_source = "host"

    entries = session_entries(lines)
    messages = assistant_messages(entries)
    agent_done = (attempt / "agent" / "pi-exit-code").exists()

    return {
        "task": attempt.parent.name.removeprefix("instance_"),
        "trial": attempt.name,
        "phase": "after_agent" if agent_done else "agent",
        "containers": {name: status for name, status in containers.items() if name.startswith(f"{attempt.name}__")},
        "agent_minutes_so_far": agent_minutes(entries),
        "session_source": session_source,
        "tokens": usage_totals(messages),
        "last_assistant_text": last_assistant_text(messages),
        "trial_log_tail": last_lines(attempt / "trial.log"),
        "harbor_log_tail": last_lines(attempt / "harbor.log"),
    }


def finished_agent_minutes(attempt: Path) -> float | None:
    # Agent session span of a finished trial; verifier time is not included.
    entries = session_entries(host_session_lines(attempt))
    if not session_times(entries):
        return None
    return agent_minutes(entries)


def eta_estimate(
    live: list[dict[str, Any]], not_started: int, finished: list[float], concurrency: int
) -> dict[str, Any] | None:
    # Remaining work = each live trial's expected rest + every unstarted trial, spread over the concurrency slots.
    if not finished:
        return None

    def minutes_for(per_trial: float) -> float:
        rest = sum(max(per_trial - trial["agent_minutes_so_far"], MIN_REMAINING_MINUTES) for trial in live)
        return round((rest + not_started * per_trial) / concurrency, 1)

    mean = statistics.mean(finished)
    p90 = sorted(finished)[min(len(finished) - 1, int(len(finished) * 0.9))]
    median = statistics.median(finished)
    return {
        "minutes": minutes_for(mean),
        "range_minutes": [minutes_for(median), minutes_for(p90)],
        "method": (
            "remaining live trials plus unstarted trials at the mean agent duration, divided by concurrency; "
            "verifier time is not included"
        ),
    }


def total_trials(run_dir: Path) -> tuple[int, int]:
    # EXEC-1: planned trials = split tasks × repetitions; plus concurrency, from setup.yaml and the split file.
    setup = yaml.safe_load((run_dir / "setup.yaml").read_text(encoding="utf-8"))
    split = json.loads((REPO / "datasets" / setup["dataset"] / "split.json").read_text(encoding="utf-8"))
    return len(split[setup["split"]]) * setup["repetitions"], setup["concurrency"]


def main() -> None:
    # Harbor's logs contain box-drawing characters that a Windows console's code page cannot encode.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    arg = sys.argv[1] if len(sys.argv) > 1 else None
    containers = docker_ps()
    if arg:
        run_dir, selected_by = Path(arg), "argument"
    else:
        run_dir, selected_by = default_run_dir(RUNS_DIR, containers)
    trials_dir = run_dir / "trials"

    live_attempts = unfinished_attempts(trials_dir)
    live = [trial_snapshot(attempt, containers) for attempt in live_attempts]
    finished_attempts = [a for a in latest_attempts(trials_dir) if (a / "result.json").exists()]
    finished = [minutes for minutes in map(finished_agent_minutes, finished_attempts) if minutes is not None]

    total, concurrency = total_trials(run_dir)
    finished_count = finished_trials(trials_dir)
    not_started = total - finished_count - len(live_attempts)
    snapshot = {
        "run": run_dir.name,
        "selected_by": selected_by,
        "progress": {
            "total_trials": total,
            "finished": finished_count,
            "running": len(live_attempts),
            "not_started": not_started,
        },
        "eta": eta_estimate(live, not_started, finished, concurrency),
        "running": live,
        "docker_containers": [f"{name} | {status}" for name, status in containers.items()],
    }
    print(json.dumps(snapshot, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
