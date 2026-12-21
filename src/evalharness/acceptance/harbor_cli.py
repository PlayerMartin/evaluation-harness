"""Acceptance's Harbor calls: `harbor lint` (ACC-4) and the oracle's trials (ACC-29, ACC-30)."""

import json
import os
import secrets
import subprocess
from pathlib import Path

import yaml

from evalharness import EvalHarnessError
from evalharness.acceptance.entity import Trial

TRIES = 3  # ACC-30
# Task dirs per `harbor lint`: Windows caps a command line at 32,767 characters, ~90 per absolute task dir here.
LINT_BATCH = 100


def lint(harbor: list[str], task_dirs: list[Path]) -> dict[str, list[str]]:
    """ACC-4: findings per task id; tasks without findings are absent."""
    findings: dict[str, list[str]] = {}
    for start in range(0, len(task_dirs), LINT_BATCH):
        batch = [d.resolve() for d in task_dirs[start : start + LINT_BATCH]]
        result = subprocess.run(
            [*harbor, "lint", "--json", *[str(d) for d in batch]],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=harbor_env(),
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


def run_trial(harbor: list[str], task_dir: Path, trials_dir: Path, name: str) -> Trial:
    """ACC-29, ACC-30: up to 3 tries of the oracle; a reward or a verifier timeout ends it."""
    for _ in range(TRIES - 1):
        trial = run_try(harbor, task_dir, trials_dir / f"{name}-{secrets.token_hex(4)}", name)
        if trial.outcome in ("reward", "verifier timeout"):
            return trial
    return run_try(harbor, task_dir, trials_dir / f"{name}-{secrets.token_hex(4)}", name)


def run_try(harbor: list[str], task_dir: Path, trial_dir: Path, name: str) -> Trial:
    trial_dir.mkdir(parents=True)
    config_path = trial_dir / "harbor-config.yaml"
    config = trial_config(task_dir, trial_dir)
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8", newline="\n")
    with (trial_dir / "harbor.log").open("w", encoding="utf-8", newline="\n") as log:
        command = [*harbor, "trials", "start", "-c", str(config_path)]
        subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=harbor_env(),
            check=False,
        )
    result_path = trial_dir / "result.json"
    if not result_path.is_file():
        return Trial(name, "infrastructure", None, "no result.json (see harbor.log)", trial_dir)
    return classify(json.loads(result_path.read_text(encoding="utf-8")), name, trial_dir)


def trial_config(task_dir: Path, trial_dir: Path) -> dict[str, object]:
    """ACC-29: one oracle trial of the task, containers deleted afterwards."""
    # The trial name names the Docker Compose projects, so it must be unique (the token) and lowercase.
    return {
        "trial_name": trial_dir.name,
        "trials_dir": str(trial_dir.parent.resolve()),
        "task": {"path": str(task_dir.resolve())},
        "agent": {"name": "oracle"},
        "environment": {"type": "docker", "delete": True},
    }


def harbor_env() -> dict[str, str]:
    # Harbor reads task files without an encoding; on Windows only UTF-8 mode reads them right (facts/harbor.md).
    return {**os.environ, "PYTHONUTF8": "1"}


def classify(result: dict[str, object], name: str, trial_dir: Path) -> Trial:
    """ACC-30: Harbor's result.json -> the trial's outcome."""
    exception = result.get("exception_info") or {}
    error = str(exception.get("exception_type", "")) if isinstance(exception, dict) else ""
    verifier_result = result.get("verifier_result") or {}
    rewards = verifier_result.get("rewards") if isinstance(verifier_result, dict) else None
    reward = rewards.get("reward") if isinstance(rewards, dict) else None
    if error == "VerifierTimeoutError":
        return Trial(name, "verifier timeout", None, error, trial_dir)
    if error == "HealthcheckError":
        return Trial(name, "healthcheck", None, error, trial_dir)
    if error or reward is None:
        return Trial(name, "infrastructure", None, error or "no reward", trial_dir)
    return Trial(name, "reward", float(reward), "", trial_dir)
