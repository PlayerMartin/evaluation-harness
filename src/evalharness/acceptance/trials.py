"""Acceptance's Harbor and Docker calls: lint, oracle trials, image pulls and cleanup (ACC-28, ACC-29)."""

import json
import secrets
import subprocess
from datetime import datetime
from pathlib import Path

import yaml

from evalharness import EvalHarnessError
from evalharness.acceptance.entity import Commands, Trial

TRIES = 3  # ACC-30
LINT_BATCH = 100  # task dirs per `harbor lint`


def lint(commands: Commands, task_dirs: list[Path]) -> dict[str, list[str]]:
    """ACC-4: findings per task id; tasks without findings are absent."""
    findings: dict[str, list[str]] = {}
    for start in range(0, len(task_dirs), LINT_BATCH):
        batch = [d.resolve() for d in task_dirs[start : start + LINT_BATCH]]
        result = subprocess.run(
            [*commands.harbor, "lint", "--json", *[str(d) for d in batch]],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=commands.harbor_env,
            check=False,
        )
        try:
            items = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise EvalHarnessError(f"harbor lint failed: {result.stdout}{result.stderr}") from exc
        for item in items:
            path = Path(item["path"]).resolve()
            task_dir = next(d for d in batch if path == d or d in path.parents)  # a finding names a file in it
            findings.setdefault(task_dir.name, []).append(f"{item['rule']}: {item['message']}")
    return findings


def pull(commands: Commands, image: str) -> str | None:
    """ACC-5: None once pulled, else the last try's error."""
    error = ""
    for _ in range(TRIES):
        result = subprocess.run(
            [*commands.docker, "pull", image],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode == 0:
            return None
        error = (result.stderr or result.stdout).strip()[-300:]
    return error


def remove_images(commands: Commands, image: str) -> None:
    """ACC-28: task images are GBs each; Harbor removes the images it built, not the pulled ones or the cache."""
    for command in (["image", "rm", "--force", image], ["builder", "prune", "--force"]):
        subprocess.run([*commands.docker, *command], capture_output=True, check=False)


def run_trial(commands: Commands, task_dir: Path, trials_dir: Path, name: str) -> Trial:
    """ACC-29, ACC-30: up to 3 tries of the oracle; a reward or a verifier timeout ends it."""
    for number in range(1, TRIES + 1):
        trial = run_try(commands, task_dir, trials_dir / f"{name}-{secrets.token_hex(4)}", name)
        if trial.outcome in ("reward", "verifier timeout") or number == TRIES:
            return trial
    raise AssertionError("unreachable: the last try always returns")


def run_try(commands: Commands, task_dir: Path, trial_dir: Path, name: str) -> Trial:
    trial_dir.mkdir(parents=True)
    # The trial name names the Docker Compose projects, so it must be unique (the token) and lowercase.
    config = {
        "trial_name": trial_dir.name,
        "trials_dir": str(trial_dir.parent.resolve()),
        "task": {"path": str(task_dir.resolve())},
        "agent": {"name": "oracle"},
        "environment": {"type": "docker", "delete": True},
    }
    config_path = trial_dir / "harbor-config.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8", newline="\n")
    with (trial_dir / "harbor.log").open("w", encoding="utf-8", newline="\n") as log:
        command = [*commands.harbor, "trials", "start", "-c", str(config_path)]
        subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=commands.harbor_env,
            check=False,
        )
    result_path = trial_dir / "result.json"
    if not result_path.is_file():
        return Trial(name, "infrastructure", None, "no result.json (see harbor.log)", trial_dir, None)
    return classify(json.loads(result_path.read_text(encoding="utf-8")), name, trial_dir)


def classify(result: dict[str, object], name: str, trial_dir: Path) -> Trial:
    """ACC-30: Harbor's result.json -> the trial's outcome."""
    exception = result.get("exception_info") or {}
    error = str(exception.get("exception_type", "")) if isinstance(exception, dict) else ""
    verifier_result = result.get("verifier_result") or {}
    rewards = verifier_result.get("rewards") if isinstance(verifier_result, dict) else None
    reward = rewards.get("reward") if isinstance(rewards, dict) else None
    seconds = phase_seconds(result.get("verifier"))
    if error == "VerifierTimeoutError":
        return Trial(name, "verifier timeout", None, error, trial_dir, seconds)
    if error == "HealthcheckError":
        return Trial(name, "healthcheck", None, error, trial_dir, seconds)
    if error or reward is None:
        return Trial(name, "infrastructure", None, error or "no reward", trial_dir, seconds)
    return Trial(name, "reward", float(reward), "", trial_dir, seconds)


def phase_seconds(phase: object) -> float | None:
    """ACC-9: a phase's duration from its `started_at`/`finished_at`."""
    if not isinstance(phase, dict) or not phase.get("started_at") or not phase.get("finished_at"):
        return None
    started = datetime.fromisoformat(str(phase["started_at"]).replace("Z", "+00:00"))
    finished = datetime.fromisoformat(str(phase["finished_at"]).replace("Z", "+00:00"))
    return (finished - started).total_seconds()
