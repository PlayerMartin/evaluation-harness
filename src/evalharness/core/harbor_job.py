"""Translate (benchmark, profile, tasks) into a Harbor JobConfig.

The config is written as YAML and run with ``harbor jobs start -c``.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from evalharness.agents.configured_pi import ExtensionPayload
from evalharness.core.benchmark import Benchmark, PreparedDataset
from evalharness.core.pi_runtime import mount
from evalharness.profiles import AgentProfile


def extension_payloads(profile: AgentProfile) -> list[dict[str, Any]]:
    return [
        ExtensionPayload(
            name=ext.resolved_name,
            host_path=str(ext.local_path),
            entries=ext.entry_points(),
        ).model_dump()
        for ext in profile.extensions
    ]


def agent_config(profile: AgentProfile, import_path: str) -> dict[str, Any]:
    kwargs = {
        "version": profile.pi_version,
        "reasoning_effort": profile.thinking,
        "max_turns": profile.max_turns,
        "model_api": profile.model_api,
        "prompt_template_path": str(profile.prompt_template)
        if profile.prompt_template
        else None,
        "extensions": extension_payloads(profile) or None,
        "extra_args": profile.extra_args or None,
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


def build_job_config(
    *,
    benchmark: Benchmark,
    profile: AgentProfile,
    prepared: PreparedDataset,
    task_names: list[str],
    job_name: str,
    jobs_dir: Path,
    repeats: int,
    n_concurrent: int,
    pi_runtime: Path,
    run_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    config: dict[str, Any] = {
        "job_name": job_name,
        "jobs_dir": str(jobs_dir),
        "n_attempts": repeats,
        "n_concurrent_trials": n_concurrent,
        "quiet": False,  # show Harbor's per-trial progress; set harbor: {quiet: true} in a run config to hide it
        "environment": {"type": "docker", "delete": True, "mounts": [mount(pi_runtime)]},
        "agents": [agent_config(profile, benchmark.agent_import_path)],
        "datasets": [prepared.harbor_dataset(task_names)],
    }
    config = deep_merge(config, benchmark.harbor_overrides())
    config = deep_merge(config, run_overrides or {})
    # Lists replace when merged; extra mounts from overrides must not drop the Pi runtime.
    mounts = config["environment"].get("mounts") or []
    if mount(pi_runtime) not in mounts:
        config["environment"]["mounts"] = [mount(pi_runtime), *mounts]
    return config


def validate_job_config(config: dict[str, Any]) -> None:
    """Validate against Harbor's own schema; raises pydantic.ValidationError."""
    from harbor.models.job.config import JobConfig

    JobConfig.model_validate(config)


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge dicts; lists and scalars in ``override`` replace."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result
