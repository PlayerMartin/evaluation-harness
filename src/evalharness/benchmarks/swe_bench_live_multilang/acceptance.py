"""SBL-11: SWE-bench-Live's facts for acceptance."""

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
from evalharness.benchmarks.swe_bench_live_multilang.adapter import NAME
from evalharness.benchmarks.swe_bench_live_multilang.grade import resolve_test_case


def read_task(task_dir: Path) -> AcceptanceTask:
    toml = read_toml(task_dir)
    config = read_json(task_dir / "tests" / "config.json")
    return AcceptanceTask(
        id=task_dir.name,
        benchmark=NAME,
        dir=task_dir,
        repo_dir="/testbed",  # SBL-6
        repo=str(toml["metadata"]["repo"]),
        base_commit=str(toml["metadata"]["base_commit"]),
        image=task_image(task_dir, toml),
        f2p=tuple(str(t) for t in config["FAIL_TO_PASS"]),
        p2p=tuple(str(t) for t in config["PASS_TO_PASS"]),
        gold=read_patch(task_dir / "solution" / "solution.patch"),
        test=read_patch(task_dir / "tests" / "test.patch"),
        instruction=read_text(task_dir / "instruction.md"),
        verifier_timeout_sec=verifier_timeout_sec(toml),
        verifier_offline=verifier_offline(toml),
    )


def graded_results(task: AcceptanceTask, verifier_dir: Path) -> dict[str, bool] | None:
    """ACC-18: per graded test (`f2p:<id>`, `p2p:<id>`) whether it passed; None without per-test results."""
    path = verifier_dir / "status.json"
    if not path.is_file():
        return None
    statuses = {str(k): str(v) for k, v in read_json(path).items()}
    results = {}
    # SBL-7's judgment, as upstream's: F2P passes on `pass`, P2P fails when missing or on `fail`.
    for test in task.f2p:
        key = resolve_test_case(test, statuses)
        results[f"f2p:{test}"] = key is not None and "pass" in statuses[key].lower()
    for test in task.p2p:
        key = resolve_test_case(test, statuses)
        results[f"p2p:{test}"] = key is not None and "fail" not in statuses[key].lower()
    return results
