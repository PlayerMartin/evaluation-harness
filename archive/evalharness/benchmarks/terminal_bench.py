"""Terminal-Bench 4.1 from the Harbor registry, graded by its own verifiers (upstream already grades every task
in a separate verifier container, from declared artifacts)."""

from __future__ import annotations

import shutil
from pathlib import Path

from evalharness.benchmark import Benchmark
from evalharness.tasks import harbor_download

DATASET = "terminal-bench/terminal-bench@4.1.0"


def materialize(work_dir: Path, tasks_dir: Path) -> None:
    source = harbor_download(DATASET, work_dir / "download")
    for task in sorted(source.iterdir()):
        if (task / "task.toml").is_file():
            shutil.move(str(task), tasks_dir / task.name)


def tags(name, config, work_dir) -> list[str]:
    # The registry has no CPU-only package, so the CPU variant is the full dataset minus GPU tasks.
    return [] if config.environment.gpus else ["cpu"]


def group(name, config) -> str:
    return (config.metadata or {}).get("category") or "unknown"


BENCHMARK = Benchmark(
    name="terminal-bench",
    description="Terminal-Bench 4.1 (66 tasks; default filter 'cpu': 63), graded by the upstream verifiers",
    pin="4.1.0",
    expected_tasks=66,
    expected_tags={"cpu": 63},
    default_filter="cpu",
    materialize=materialize,
    tags=tags,
    group=group,
)
