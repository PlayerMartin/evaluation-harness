"""Stands in for `harbor trials start -c <config>` and `harbor trials regrade`: writes what Harbor writes, per a
scenario.

The scenario file (env FAKE_HARBOR_SCENARIOS) maps a trial id to one scenario, or a list of them, one per
attempt (a regrade is an attempt too). Missing trials pass. Keys: result (false: no result.json), exception,
agent_started, replies ([stop, error_message, output]), exit_code (null: none written), stderr, reward (null: none),
trial_log, wait_for_ctrl_c. A regrade uses only reward.
"""

import json
import os
import shutil
import signal
import sys
import time
from pathlib import Path

import yaml


def main() -> None:
    if sys.argv[1:3] == ["trials", "regrade"]:
        regrade()
        return
    config = yaml.safe_load(Path(sys.argv[sys.argv.index("-c") + 1]).read_text(encoding="utf-8"))
    trial_dir = Path(config["trials_dir"]) / config["trial_name"]
    trial_id = Path(config["trials_dir"]).name
    attempt = int(config["trial_name"].split("-")[1])
    scenarios = json.loads(Path(os.environ["FAKE_HARBOR_SCENARIOS"]).read_text(encoding="utf-8"))
    scenario = scenarios.get(trial_id, {})
    if isinstance(scenario, list):
        scenario = scenario[attempt - 1]
    (trial_dir / "agent").mkdir(parents=True, exist_ok=True)
    print(f"fake harbor: {trial_id} attempt {attempt}")

    if scenario.get("wait_for_ctrl_c"):
        cancelled = []
        signal.signal(signal.SIGINT, lambda *_: cancelled.append(True))
        while not cancelled:
            time.sleep(0.05)
        write_result(trial_dir, {"exception_info": exception("CancelledError")})
        return

    write_session(trial_dir, scenario.get("replies", [["toolUse", "", 40], ["stop", "", 10]]))
    if scenario.get("exit_code", 0) is not None:
        (trial_dir / "agent" / "pi-exit-code").write_text(f"{scenario.get('exit_code', 0)}\n", encoding="utf-8")
    (trial_dir / "agent" / "pi-stderr.txt").write_text(scenario.get("stderr", ""), encoding="utf-8")
    (trial_dir / "trial.log").write_text(scenario.get("trial_log", "DEBUG trial started\n"), encoding="utf-8")
    if scenario.get("result", True) is False:
        return
    reward = scenario.get("reward", 1.0)
    result: dict[str, object] = {
        "trial_name": config["trial_name"],
        "verifier_result": {"rewards": {"reward": reward}} if reward is not None else None,
        "agent_execution": {"started_at": "2026-12-05T10:00:00"} if scenario.get("agent_started", True) else None,
        "agent_result": {"n_output_tokens": 50} if scenario.get("agent_started", True) else None,
        "started_at": "2026-12-05T09:58:00",
        "finished_at": "2026-12-05T10:05:00",
        "environment_setup": {"started_at": "2026-12-05T09:58:01"},
        "agent_setup": {"started_at": "2026-12-05T09:59:00"},
    }
    if scenario.get("exception"):
        result["exception_info"] = exception(scenario["exception"])
    write_result(trial_dir, result)


def regrade() -> None:
    """Like Harbor's regrade: a new trial dir with the source's agent/ and artifacts/, its agent_result and agent
    exception kept, no phase times of the agent run, the regrade's own trial times, and only the verifier run."""
    source = Path(sys.argv[3])
    trial_dir = Path(sys.argv[sys.argv.index("-o") + 1]) / sys.argv[sys.argv.index("--trial-name") + 1]
    trial_id = trial_dir.parent.name
    attempt = int(trial_dir.name.split("-")[1])
    task_dir = Path(sys.argv[sys.argv.index("-p") + 1])
    print(f"fake harbor: regrade {trial_id} attempt {attempt} with {task_dir.name}")
    scenarios = json.loads(Path(os.environ["FAKE_HARBOR_SCENARIOS"]).read_text(encoding="utf-8"))
    scenario = scenarios.get(trial_id, {})
    if isinstance(scenario, list):
        scenario = scenario[attempt - 1]
    source_result = json.loads((source / "result.json").read_text(encoding="utf-8"))
    trial_dir.mkdir(parents=True, exist_ok=True)
    for name in ("agent", "artifacts"):
        if (source / name).is_dir():
            shutil.copytree(source / name, trial_dir / name)
    reward = scenario.get("reward", 1.0)
    result: dict[str, object] = {
        "trial_name": trial_dir.name,
        "verifier_result": {"rewards": {"reward": reward}} if reward is not None else None,
        "agent_result": source_result.get("agent_result"),
        "exception_info": source_result.get("exception_info"),
        "agent_execution": None,
        "environment_setup": None,
        "agent_setup": None,
        "started_at": "2026-12-14T17:00:00",
        "finished_at": "2026-12-14T17:01:00",
        "verifier": {"started_at": "2026-12-14T17:00:01"},
    }
    write_result(trial_dir, result)


def exception(name: str) -> dict[str, str]:
    return {"exception_type": name, "exception_message": f"{name} in fake harbor", "exception_traceback": ""}


def write_session(trial_dir: Path, replies: list[list[object]]) -> None:
    sessions = trial_dir / "agent" / "sessions"
    sessions.mkdir(parents=True)
    lines = [{"type": "session", "id": "s1"}, {"type": "message", "message": {"role": "user", "content": "task"}}]
    for stop, error, output in replies:
        message = {"role": "assistant", "stopReason": stop, "usage": {"input": 100, "output": output, "cacheRead": 50}}
        if error:
            message["errorMessage"] = error
        lines.append({"type": "message", "message": message})
    text = "".join(json.dumps(line) + "\n" for line in lines)
    (sessions / "2026-12-05T10-00-00-000Z_01a2.jsonl").write_text(text, encoding="utf-8")


def write_result(trial_dir: Path, result: dict[str, object]) -> None:
    (trial_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
