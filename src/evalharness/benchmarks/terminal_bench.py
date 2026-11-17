"""Terminal-Bench 4.1 (CPU-only tasks), downloaded from the Harbor registry and graded by its own verifiers."""

from __future__ import annotations

import shutil
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evalharness import EvalHarnessError
from evalharness.benchmark import Benchmark, PrepareContext, PreparedDataset
from evalharness.harbor import harbor_executable

PREPARED_MARKER = "PREPARED"


@dataclass(frozen=True)
class Release:
    dataset: str  # Harbor registry ref, org/name@version
    n_tasks: int


# The registry has no terminal-bench-cpu@4.1.0 package, so the CPU variant is the full dataset minus GPU tasks.
RELEASES: dict[str, Release] = {
    "4.1.0-cpu": Release(dataset="terminal-bench/terminal-bench@4.1.0", n_tasks=63),
}


class PrepareError(EvalHarnessError):
    pass


def fetch_tasks(dest: Path, dataset: str) -> None:
    """``harbor download`` the dataset into ``dest/<dataset name>/<task>/``."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    result = subprocess.run(
        [harbor_executable(), "download", dataset, "--export", "-o", str(dest)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise PrepareError(f"harbor download {dataset} failed:\n{(result.stderr or result.stdout).strip()}")


def tasks_dir(src: Path, dataset: str) -> Path:
    return src / dataset.split("@")[0].split("/")[-1]


def read_task(task_dir: Path) -> dict[str, Any]:
    return tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))


class TerminalBench(Benchmark):
    name = "terminal-bench"
    description = "Terminal-Bench 4.1, CPU-only tasks (63 of 66), graded by the upstream verifiers"
    default_version = "4.1.0-cpu"
    primary_metric = "reward"
    agent_network = "open"

    def prepare(self, ctx: PrepareContext) -> PreparedDataset:
        release = RELEASES.get(ctx.version)
        if release is None:
            raise PrepareError(f"Unknown {self.name} version {ctx.version!r}; known: {', '.join(RELEASES)}")
        src = ctx.cache_dir / "src"
        root = tasks_dir(src, release.dataset)
        marker = ctx.cache_dir / PREPARED_MARKER
        if (
            ctx.force
            or not marker.exists()
            or marker.read_text(encoding="utf-8").strip() != release.dataset
            or not root.is_dir()
        ):
            marker.unlink(missing_ok=True)
            fetch_tasks(src, release.dataset)
            marker.write_text(release.dataset, encoding="utf-8")

        configs = {p.name: read_task(p) for p in sorted(root.iterdir()) if (p / "task.toml").is_file()}
        tasks = [name for name, cfg in configs.items() if not cfg.get("environment", {}).get("gpus")]
        if len(tasks) != release.n_tasks:
            raise PrepareError(
                f"Expected {release.n_tasks} CPU tasks in {release.dataset}, found {len(tasks)}; "
                "re-run with force to download again"
            )
        groups = {t: configs[t].get("metadata", {}).get("category") or "unknown" for t in tasks}
        return PreparedDataset(task_names=tasks, path=root, groups=groups)

    def task_images(self, prepared: PreparedDataset, task_names: list[str]) -> dict[str, str]:
        images = {}
        for task in task_names:
            if image := read_task(prepared.path / task).get("environment", {}).get("docker_image"):
                images[task] = image
        return images
