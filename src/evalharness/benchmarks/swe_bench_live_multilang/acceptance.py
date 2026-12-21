"""SBL-11: SWE-bench-Live's facts for acceptance."""

from pathlib import Path

from evalharness.acceptance.entity import AcceptanceTask
from evalharness.acceptance.shared import patch_paths, read_text, read_toml, task_image
from evalharness.benchmarks.swe_bench_live_multilang.adapter import NAME


def read_task(task_dir: Path) -> AcceptanceTask:
    toml = read_toml(task_dir)
    return AcceptanceTask(
        id=task_dir.name,
        benchmark=NAME,
        dir=task_dir,
        repo_dir="/testbed",  # SBL-6
        base_commit=str(toml["metadata"]["base_commit"]),
        image=task_image(task_dir, toml),
        gold_paths=patch_paths(read_text(task_dir / "solution" / "solution.patch")),
        test_paths=patch_paths(read_text(task_dir / "tests" / "test.patch")),
        instruction=read_text(task_dir / "instruction.md"),
    )
