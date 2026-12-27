"""One attempt = one `harbor trials start` into `trials/<trial-id>/attempt-<n>-<token>/` (EXEC-2, RES-1)."""

import re
import secrets
import subprocess
from pathlib import Path

import yaml

from evalharness.extension import Extension
from evalharness.pi_agent import IMPORT_PATH, RUNTIME_MOUNT
from evalharness.run_setup import Setup

ATTEMPT_DIR = re.compile(r"attempt-(\d+)-[0-9a-f]{8}")


def attempt_dirs(trial_dir: Path) -> dict[int, Path]:
    """Attempt dirs by number."""
    if not trial_dir.is_dir():
        return {}
    matches = [ATTEMPT_DIR.fullmatch(p.name) for p in trial_dir.iterdir() if p.is_dir()]
    return {int(m.group(1)): trial_dir / m.group(0) for m in matches if m}


def next_attempt_dir(trial_dir: Path) -> Path:
    """EXEC-17: one above the highest existing attempt, cancelled ones included."""
    number = max(attempt_dirs(trial_dir), default=0) + 1
    # EXEC-17: the dir name is Harbor's trial_name, which names the Docker Compose projects, so it must be unique.
    return trial_dir / f"attempt-{number}-{secrets.token_hex(4)}"


def last_attempt_dir(trial_dir: Path) -> Path | None:
    """RES-7: the attempt with the highest number."""
    dirs = attempt_dirs(trial_dir)
    return dirs[max(dirs)] if dirs else None


def harbor_config(
    setup: Setup, task_dir: Path, attempt_dir: Path, agent_dir: Path, pi_image: str, extensions: list[Extension]
) -> dict[str, object]:
    """Harbor's trial config. The trial dir Harbor writes is the attempt dir itself."""
    mounts: list[dict[str, object]] = [
        {"type": "image", "source": pi_image, "target": str(RUNTIME_MOUNT), "read_only": True}
    ]
    for extension in extensions:  # AGENT-19
        if extension.mounts is not None:
            mounts += extension.mounts(task_dir.name)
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
            "mounts": mounts,
        },
    }


def run_attempt(
    harbor: list[str],
    attempt_dir: Path,
    config: dict[str, object],
    env: dict[str, str],
    extensions: list[Extension],
) -> None:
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
    for extension in extensions:  # AGENT-19
        if extension.after_attempt is not None:
            extension.after_attempt(attempt_dir)


def run_regrade(harbor: list[str], source: Path, task_dir: Path, attempt_dir: Path, env: dict[str, str]) -> None:
    """EXEC-23: Harbor regrades `source` into the new attempt dir; its console output goes to harbor.log."""
    attempt_dir.mkdir(parents=True)
    with (attempt_dir / "harbor.log").open("w", encoding="utf-8") as log:
        command = [
            *harbor,
            "trials",
            "regrade",
            str(source.resolve()),
            "-p",
            str(task_dir.resolve()),
            "-o",
            str(attempt_dir.parent.resolve()),
            "--trial-name",
            attempt_dir.name,
        ]
        subprocess.run(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=env, check=False)
