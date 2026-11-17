"""Everything that talks to Harbor: job configs, running ``harbor jobs start``, reading trial results."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import yaml

from evalharness import EvalHarnessError
from evalharness.agents.pi import ExtensionPayload
from evalharness.profile import AgentProfile

HarborRunner = Callable[[Path, dict[str, str]], None]
TrialResult = tuple[Path, dict[str, Any]]


def extension_payloads(profile: AgentProfile) -> list[dict[str, Any]]:
    return [
        ExtensionPayload(name=ext.resolved_name, host_path=str(ext.local_path), entries=ext.entry_points()).model_dump()
        for ext in profile.extensions
    ]


def agent_config(profile: AgentProfile, import_path: str) -> dict[str, Any]:
    kwargs = {
        "version": profile.pi_version,
        "reasoning_effort": profile.thinking,
        "thinking_budget": profile.thinking_budget or None,
        "max_turns": profile.max_turns,
        "model_api": profile.model_api,
        "prompt_template_path": str(profile.prompt_template) if profile.prompt_template else None,
        "extensions": extension_payloads(profile) or None,
        "extra_args": profile.extra_args or None,
        "context_window": profile.context_window,
        "max_tokens": profile.max_tokens,
    }
    config = {
        "import_path": import_path,
        "model_name": profile.model,
        "base_url": profile.base_url,
        "model_api_key_name": profile.api_key_env,
        "skills": [str(p) for p in profile.skills] or None,
        "env": profile.merged_env() or None,
        "kwargs": {k: v for k, v in kwargs.items() if v is not None},
    }
    return {k: v for k, v in config.items() if v is not None}


def job_config(
    *,
    job_name: str,
    jobs_dir: Path,
    agent: dict[str, Any],
    dataset: dict[str, Any],
    n_concurrent: int,
    n_attempts: int = 1,
    mounts: list[dict[str, Any]] = (),
    overrides: Iterable[dict[str, Any]] = (),
) -> dict[str, Any]:
    """A Harbor JobConfig; each override is deep-merged in order."""
    config: dict[str, Any] = {
        "job_name": job_name,
        "jobs_dir": str(jobs_dir),
        "n_attempts": n_attempts,
        "n_concurrent_trials": n_concurrent,
        "quiet": False,
        "environment": {"type": "docker", "delete": True},
        "agents": [agent],
        "datasets": [dataset],
    }
    for override in overrides:
        config = _deep_merge(config, override)
    if mounts:
        # Lists replace when merged, so mounts from overrides must not drop the required ones.
        extra = config["environment"].get("mounts") or []
        config["environment"]["mounts"] = [*mounts, *(m for m in extra if m not in mounts)]
    return config


def write_job(config: dict[str, Any], path: Path) -> None:
    from harbor.models.job.config import JobConfig

    JobConfig.model_validate(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")


def run_harbor_job(config_path: Path, env: dict[str, str]) -> None:
    result = subprocess.run([harbor_executable(), "jobs", "start", "-c", str(config_path)], check=False, env=env)
    if result.returncode != 0:
        raise EvalHarnessError(f"harbor exited with code {result.returncode} for {config_path}")


def run_job(config: dict[str, Any], path: Path, env: dict[str, str], harbor: HarborRunner) -> dict[str, TrialResult]:
    """Write, run and read a single-attempt job, keyed by task name."""
    write_job(config, path)
    harbor(path, env)
    return results_by_task(job_dir(config))


def job_dir(config: dict[str, Any]) -> Path:
    return Path(config["jobs_dir"]) / config["job_name"]


def trial_results(job_dir: Path) -> list[TrialResult]:
    return [(p.parent, json.loads(p.read_text(encoding="utf-8"))) for p in sorted(job_dir.glob("*/result.json"))]


def results_by_task(job_dir: Path) -> dict[str, TrialResult]:
    """Only for jobs with one trial per task. Harbor prefixes task names with the dataset; that's dropped."""
    return {task_name(data): (trial_dir, data) for trial_dir, data in trial_results(job_dir)}


def task_name(result: dict[str, Any]) -> str:
    return (result.get("task_name") or "").split("/")[-1]


def harbor_executable() -> str:
    scripts = Path(sys.executable).parent
    for name in ("harbor", "harbor.exe"):
        if (scripts / name).exists():
            return str(scripts / name)
    found = shutil.which("harbor")
    if not found:
        raise EvalHarnessError("harbor executable not found; install the project with `uv sync`")
    return found


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result
