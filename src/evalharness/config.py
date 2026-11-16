"""Run configuration: which benchmark, which profile, which tasks, how often."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, field_validator

from evalharness.splits import SplitName

# Set per chunk by evalharness; overriding them breaks where results are written and read.
RESERVED_HARBOR_KEYS = {"job_name", "jobs_dir", "datasets"}


class SubsetSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    size: int = Field(ge=1)
    seed: int = 0


class RunConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    benchmark: str
    version: str | None = None
    profile: Path
    split: SplitName = "dev"
    subset: SubsetSpec | None = None
    tasks: list[str] | None = Field(
        default=None, description="Explicit task names; overrides split/subset"
    )
    repeats: int = Field(default=1, ge=1)
    n_concurrent: int = Field(default=3, ge=1)
    chunk_size: int | None = Field(
        default=None,
        ge=1,
        description="Tasks per Harbor job; None = one job for all tasks",
    )
    env_file: Path | None = Path(".env")
    image_cache: Literal["none", "docker"] = "none"
    prefetch_chunks: int = Field(default=1, ge=0)
    harbor: dict[str, Any] = Field(
        default_factory=dict, description="Partial Harbor JobConfig, deep-merged last"
    )

    @field_validator("name")
    @classmethod
    def _safe_name(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
            raise ValueError("name may only use letters, digits, '.', '_' and '-' (it becomes a directory name)")
        return value

    @field_validator("tasks")
    @classmethod
    def _tasks_listed_once(cls, value: list[str] | None) -> list[str] | None:
        if value is not None:
            if not value:
                raise ValueError("tasks is empty; remove it to use split/subset")
            if len(set(value)) != len(value):
                raise ValueError("tasks lists a task more than once")
        return value

    @field_validator("harbor")
    @classmethod
    def _no_layout_overrides(cls, value: dict[str, Any]) -> dict[str, Any]:
        reserved = sorted(RESERVED_HARBOR_KEYS & value.keys())
        if reserved:
            raise ValueError(f"harbor: {', '.join(reserved)} are set by evalharness and can't be overridden")
        return value


def load_run_config(path: Path | str) -> RunConfig:
    path = Path(path).resolve()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cfg = RunConfig.model_validate(data)
    base = path.parent
    cfg.profile = resolve_path(base, cfg.profile)
    if cfg.env_file is not None:
        # An explicit env_file is relative to the config; the default .env is the workspace's (cwd).
        cfg.env_file = resolve_path(base if "env_file" in data else Path.cwd(), cfg.env_file)
    return cfg


def resolve_path(base: Path, path: Path) -> Path:
    path = path.expanduser()
    return (path if path.is_absolute() else base / path).resolve()


def load_env_file(path: Path | None) -> dict[str, str]:
    if path is None or not path.exists():
        return {}
    return {k: v for k, v in dotenv_values(path, encoding="utf-8").items() if v is not None}

