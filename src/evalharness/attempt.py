"""One attempt = one `harbor trials start` into `trials/<trial-id>/attempt-<n>/` (EXEC-2, RES-1)."""

import re
import subprocess
from pathlib import Path

import yaml

from evalharness.pi_agent import IMPORT_PATH, RUNTIME_MOUNT
from evalharness.run_setup import Setup

ATTEMPT_DIR = re.compile(r"attempt-(\d+)")


def attempt_numbers(trial_dir: Path) -> list[int]:
    if not trial_dir.is_dir():
        return []
    matches = [ATTEMPT_DIR.fullmatch(p.name) for p in trial_dir.iterdir() if p.is_dir()]
    return sorted(int(m.group(1)) for m in matches if m)


def next_attempt_dir(trial_dir: Path) -> Path:
    """EXEC-17: one above the highest existing attempt, cancelled ones included."""
    return trial_dir / f"attempt-{max(attempt_numbers(trial_dir), default=0) + 1}"


def last_attempt_dir(trial_dir: Path) -> Path | None:
    """RES-7: the highest attempt-<n>."""
    numbers = attempt_numbers(trial_dir)
    return trial_dir / f"attempt-{numbers[-1]}" if numbers else None


def harbor_config(
    setup: Setup, task_dir: Path, attempt_dir: Path, agent_dir: Path, pi_runtime: Path
) -> dict[str, object]:
    """Harbor's trial config. The trial dir Harbor writes is the attempt dir itself."""
    return {
        "trial_name": attempt_dir.name,
        "trials_dir": str(attempt_dir.parent.resolve()),
        "task": {"path": str(task_dir.resolve())},
        "agent": {
            "import_path": IMPORT_PATH,
            # AGENT-13: our agent declares no model connection, so Harbor doesn't open the endpoint by itself.
            "extra_allowed_hosts": [setup.endpoint.host],
            "kwargs": {"agent_dir": str(agent_dir.resolve()), "api_key_env": setup.endpoint.api_key_env},
        },
        "environment": {
            "type": "docker",
            "delete": True,
            "mounts": [
                {"type": "bind", "source": str(pi_runtime.resolve()), "target": str(RUNTIME_MOUNT), "read_only": True}
            ],
        },
    }


def run_attempt(harbor: list[str], attempt_dir: Path, config: dict[str, object], env: dict[str, str]) -> None:
    """Run Harbor to completion; its console output goes to harbor.log. The outcome is read from the files."""
    attempt_dir.mkdir(parents=True)
    config_path = attempt_dir / "harbor-config.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    with (attempt_dir / "harbor.log").open("w", encoding="utf-8") as log:
        command = [*harbor, "trials", "start", "-c", str(config_path)]
        subprocess.run(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=env, check=False)
    # AGENT-14: Pi names its session file itself; the run dir has one fixed name per attempt.
    sessions = sorted((attempt_dir / "agent" / "sessions").glob("*.jsonl"))
    if sessions:
        sessions[-1].replace(attempt_dir / "pi-session.jsonl")
