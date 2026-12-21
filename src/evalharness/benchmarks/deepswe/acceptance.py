"""DSW-10: DeepSWE's facts for acceptance."""

from pathlib import Path

from evalharness.acceptance.entity import AcceptanceTask
from evalharness.acceptance.shared import patch_paths, read_json, read_text, read_toml, task_image
from evalharness.benchmarks.deepswe.adapter import NAME


def read_task(task_dir: Path) -> AcceptanceTask:
    toml = read_toml(task_dir)
    config = read_json(task_dir / "tests" / "config.json")
    return AcceptanceTask(
        id=task_dir.name,
        benchmark=NAME,
        dir=task_dir,
        repo_dir="/app",  # DSW-5
        base_commit=str(config["base_commit"]),
        image=task_image(task_dir, toml),
        gold_paths=patch_paths(read_text(task_dir / "solution" / "solution.patch")),
        test_paths=patch_paths(read_text(task_dir / "tests" / "test.patch")),
        instruction=read_text(task_dir / "instruction.md"),
    )
