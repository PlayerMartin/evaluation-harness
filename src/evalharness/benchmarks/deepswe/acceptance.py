"""DSW-10: DeepSWE's facts for acceptance."""

from pathlib import Path

from evalharness.acceptance.entity import AcceptanceTask
from evalharness.acceptance.shared import (
    read_json,
    read_patch,
    read_text,
    read_toml,
    task_image,
    verifier_offline,
    verifier_timeout_sec,
)
from evalharness.benchmarks.deepswe.adapter import NAME


def read_task(task_dir: Path) -> AcceptanceTask:
    toml = read_toml(task_dir)
    config = read_json(task_dir / "tests" / "config.json")
    return AcceptanceTask(
        id=task_dir.name,
        benchmark=NAME,
        dir=task_dir,
        repo_dir="/app",  # DSW-5
        repo=str(toml["metadata"]["repository_url"]),
        base_commit=str(config["base_commit"]),
        image=task_image(task_dir, toml),
        f2p=tuple(str(t) for t in config["f2p_node_ids"]),
        p2p=tuple(str(t) for t in config["p2p_node_ids"]),
        gold=read_patch(task_dir / "solution" / "solution.patch"),
        test=read_patch(task_dir / "tests" / "test.patch"),
        instruction=read_text(task_dir / "instruction.md"),
        verifier_timeout_sec=verifier_timeout_sec(toml),
        verifier_offline=verifier_offline(toml),
    )


def graded_results(task: AcceptanceTask, verifier_dir: Path) -> dict[str, bool] | None:
    """ACC-18: per graded test (`f2p:<id>`, `p2p:<id>`) whether it passed; None without per-test results."""
    path = verifier_dir / "ctrf.json"
    if not path.is_file():
        return None
    tests = read_json(path)["results"]["tests"]
    # DSW-10: the grader names each graded test `[f2p] <id>` / `[p2p] <id>` with the id stripped (some config ids
    # end in a space); a missing one counts as failed.
    passed = {t["name"] for t in tests if t["status"] == "passed"}
    results = {f"f2p:{t}": f"[f2p] {t.strip()}" in passed for t in task.f2p}
    return results | {f"p2p:{t}": f"[p2p] {t.strip()}" in passed for t in task.p2p}
