"""Run configuration: which benchmark, which profile, which tasks, how often."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from evalharness.core.sampling import SplitName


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


def load_run_config(path: Path | str) -> RunConfig:
    path = Path(path).resolve()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cfg = RunConfig.model_validate(data)
    base = path.parent
    cfg.profile = _resolve(base, cfg.profile)
    if cfg.env_file is not None:
        cfg.env_file = _resolve(base, cfg.env_file)
    return cfg


def _resolve(base: Path, path: Path) -> Path:
    return (path if path.is_absolute() else base / path).resolve()
