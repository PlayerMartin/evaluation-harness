"""SRB-10: SWE-rebench's facts for acceptance."""

from pathlib import Path

from evalharness.acceptance.entity import AcceptanceTask
from evalharness.acceptance.shared import patch_paths, read_json, read_text, read_toml, task_image
from evalharness.benchmarks.swe_rebench_07_2026.adapter import NAME


def read_task(task_dir: Path) -> AcceptanceTask:
    toml = read_toml(task_dir)
    config = read_json(task_dir / "tests" / "config.json")
    return AcceptanceTask(
        id=task_dir.name,
        benchmark=NAME,
        dir=task_dir,
        repo_dir=".",  # SRB-5: the image's workdir, where solve.sh already runs
        base_commit=str(config["base_commit"]),
        image=task_image(task_dir, toml),
        gold_paths=patch_paths(str(config["patch"])),
        test_paths=patch_paths(str(config["test_patch"])),
        instruction=read_text(task_dir / "instruction.md"),
    )
