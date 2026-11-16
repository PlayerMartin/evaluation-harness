"""The plugin interface every benchmark implements.

A benchmark lives in ``src/evalharness/benchmarks/<name>/`` (or in an external
package registered under the ``evalharness.benchmarks`` entry point group).
Adding a benchmark = adding that folder; removing it = deleting the folder.

Only ``prepare()`` is required. Everything else has a sensible default.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from evalharness.agents.configured_pi import IMPORT_PATH as CONFIGURED_PI

if TYPE_CHECKING:
    from evalharness.core.collect import TrialRecord
    from evalharness.profiles import AgentProfile


@dataclass(frozen=True)
class PrepareContext:
    version: str
    cache_dir: Path  # writable, specific to this benchmark + version
    force: bool = False


@dataclass(frozen=True)
class PreparedDataset:
    """Harbor tasks ready to run: a local directory or a Harbor registry dataset."""

    task_names: list[str]
    path: Path | None = None
    registry_name: str | None = None
    registry_version: str | None = None
    # Optional grouping (e.g. repo or language) used to stratify dev/eval splits.
    groups: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if (self.path is None) == (self.registry_name is None):
            raise ValueError("PreparedDataset needs exactly one of 'path' or 'registry_name'")

    def harbor_dataset(self, task_names: list[str]) -> dict[str, Any]:
        entry: dict[str, Any] = {"task_names": list(task_names)}
        if self.path is not None:
            entry["path"] = str(self.path)
        else:
            entry["name"] = self.registry_name
            if self.registry_version:
                entry["version"] = self.registry_version
        return entry


@dataclass(frozen=True)
class ChunkContext:
    """Handed to ``postprocess`` after Harbor finished one chunk."""

    run_dir: Path
    job_dir: Path
    task_names: list[str]
    prepared: PreparedDataset
    version: str
    profile: AgentProfile
    env: dict[str, str]
    # For postprocess steps that start their own Harbor job (e.g. re-grading):
    harbor: Callable[[Path, dict[str, str]], None] | None = None
    n_concurrent: int = 1
    harbor_overrides: dict[str, Any] = field(default_factory=dict)  # the run config's `harbor:`


class Benchmark(ABC):
    name: ClassVar[str]
    description: ClassVar[str] = ""
    default_version: ClassVar[str]
    # Key in the metrics dict that summaries report. Harbor's default reward key is "reward".
    primary_metric: ClassVar[str] = "reward"
    # "locked": the agent gets no general internet access (only the model API).
    agent_network: ClassVar[Literal["open", "locked"]] = "open"
    # Harbor agent class. Benchmarks that need a variant (e.g. a locked-down Pi) override it.
    agent_import_path: ClassVar[str] = CONFIGURED_PI

    @abstractmethod
    def prepare(self, ctx: PrepareContext) -> PreparedDataset:
        """Produce Harbor task dirs (or point to a registry dataset). Must be idempotent."""

    def harbor_overrides(self) -> dict[str, Any]:
        """Partial Harbor JobConfig deep-merged into every job (env type, timeouts, ...)."""
        return {}

    def validate_profile(self, profile: AgentProfile) -> list[str]:
        """Return reasons why this profile can't run on this benchmark (empty = ok)."""
        errors: list[str] = []
        if self.agent_network == "locked":
            errors += [
                f"Extension {e.source!r} needs network access, but {self.name} locks the network"
                for e in profile.extensions
                if e.needs_network
            ]
        return errors

    def task_images(self, prepared: PreparedDataset, task_names: list[str]) -> dict[str, str]:
        """task name -> Docker image, used by the image cache to prefetch and evict."""
        return {}

    def postprocess(self, ctx: ChunkContext) -> None:
        """Optional second phase after a chunk (e.g. re-grading patches in a clean container)."""

    def metrics(self, record: TrialRecord) -> dict[str, float]:
        """Turn one trial into named metrics. Default: Harbor's verifier rewards as-is."""
        return dict(record.rewards)
