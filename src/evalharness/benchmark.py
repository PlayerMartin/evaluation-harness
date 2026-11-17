"""What a benchmark module provides: plain data and functions, no base class."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from harbor.models.task.config import TaskConfig

    from evalharness.config import Agent


@dataclass(frozen=True)
class GradeContext:
    """Handed to a benchmark's ``grade`` after every trial of a run has finished."""

    run_dir: Path
    cache_dir: Path  # the benchmark's .cache/tasks/<name>@<pin> directory
    trials: list[dict[str, Any]]  # trials.jsonl rows
    env: dict[str, str]
    log: Callable[[str], None] = print


@dataclass(frozen=True)
class Benchmark:
    name: str
    description: str
    pin: str  # the task set's identity: splits and the task cache are keyed by it
    expected_tasks: int
    # (work_dir, tasks_dir): write one Harbor task dir per task into tasks_dir; work_dir is scratch space that is kept.
    materialize: Callable[[Path, Path], None]
    group: Callable[[str, TaskConfig], str] = lambda name, config: ""  # stratifies the dev/eval split
    tags: Callable[[str, TaskConfig, Path], list[str]] = lambda name, config, work_dir: []
    default_filter: str | None = None  # a tag; runs keep only tasks with it unless they set another filter
    expected_tags: dict[str, int] = field(default_factory=dict)
    primary_metric: str = "reward"
    validate_agent: Callable[[Agent], list[str]] = lambda agent: []
    # Optional second phase over all trials (e.g. timing); returns grades.jsonl rows keyed by "trial".
    grade: Callable[[GradeContext], list[dict[str, Any]]] | None = None
    # (trials.jsonl row, grade row or None) -> named metrics. Default: the verifier's rewards.
    score: Callable[[dict[str, Any], dict[str, Any] | None], dict[str, float]] | None = None
    task_format: str = "1"  # bump when materialize/transform output changes, so cached tasks are rebuilt

    @property
    def cache_key(self) -> str:
        return f"{self.name}@{self.pin}+{self.task_format}"
