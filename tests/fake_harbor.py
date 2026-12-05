"""Stands in for `harbor trials start -c <config>`: writes what a real trial writes, per a scenario.

The scenario file (env FAKE_HARBOR_SCENARIOS) maps a trial id to one scenario, or a list of them, one per
attempt. Missing trials pass. Keys: result (false: no result.json), exception, agent_started, replies
([stop, error_message, output]), exit_code (null: none written), stderr, reward (null: none), trial_log,
wait_for_ctrl_c.
"""

import json
import os
import signal
import sys
import time
from pathlib import Path

import yaml


def main() -> None:
    config = yaml.safe_load(Path(sys.argv[sys.argv.index("-c") + 1]).read_text(encoding="utf-8"))
    trial_dir = Path(config["trials_dir"]) / config["trial_name"]
    trial_id = Path(config["trials_dir"]).name
    attempt = int(config["trial_name"].removeprefix("attempt-"))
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
    }
    if scenario.get("exception"):
        result["exception_info"] = exception(scenario["exception"])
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
