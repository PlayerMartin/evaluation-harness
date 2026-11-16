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

from evalharness.agents.pi import CONFIGURED_PI

if TYPE_CHECKING:
    from evalharness.profile import AgentProfile
    from evalharness.results import TrialRecord


@dataclass(frozen=True)
class PrepareContext:
    version: str
    cache_dir: Path  # writable, specific to this benchmark + version
    force: bool = False


@dataclass(frozen=True)
class PreparedDataset:
    """A directory of Harbor tasks."""

    task_names: list[str]
    path: Path
    # Optional grouping (e.g. repo or language) used to stratify dev/eval splits.
    groups: dict[str, str] = field(default_factory=dict)

    def harbor_dataset(self, task_names: list[str]) -> dict[str, Any]:
        return {"task_names": list(task_names), "path": str(self.path)}


@dataclass(frozen=True)
class ChunkContext:
    """Handed to ``postprocess`` after Harbor finished one chunk."""

    run_dir: Path
    job_dir: Path
    prepared: PreparedDataset
    env: dict[str, str]
    harbor: Callable[[Path, dict[str, str]], None]  # for postprocess steps that start their own Harbor job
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
        """Produce Harbor task dirs. Must be idempotent."""

    def prepare_cached(self, root: Path, version: str, force: bool = False) -> PreparedDataset:
        cache_dir = root / ".cache" / "datasets" / self.name / version
        cache_dir.mkdir(parents=True, exist_ok=True)
        return self.prepare(PrepareContext(version=version, cache_dir=cache_dir, force=force))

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
