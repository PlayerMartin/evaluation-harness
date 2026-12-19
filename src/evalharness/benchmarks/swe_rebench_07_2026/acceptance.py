"""SRB-10: SWE-rebench's facts for acceptance."""

from pathlib import Path

from evalharness.acceptance.entity import AcceptanceTask
from evalharness.acceptance.shared import (
    parse_patch,
    read_json,
    read_text,
    read_toml,
    task_image,
    verifier_offline,
    verifier_timeout_sec,
)
from evalharness.benchmarks.swe_rebench_07_2026.adapter import NAME


def read_task(task_dir: Path) -> AcceptanceTask:
    toml = read_toml(task_dir)
    config = read_json(task_dir / "tests" / "config.json")
    return AcceptanceTask(
        id=task_dir.name,
        benchmark=NAME,
        dir=task_dir,
        repo_dir=".",  # SRB-5: the image's workdir, where solve.sh already runs
        repo=str(config["repo"]),
        base_commit=str(config["base_commit"]),
        image=task_image(task_dir, toml),
        f2p=tuple(str(t) for t in config["FAIL_TO_PASS"]),
        p2p=tuple(str(t) for t in config["PASS_TO_PASS"]),
        gold=parse_patch(str(config["patch"])),
        test=parse_patch(str(config["test_patch"])),
        instruction=read_text(task_dir / "instruction.md"),
        verifier_timeout_sec=verifier_timeout_sec(toml),
        verifier_offline=verifier_offline(toml),
    )


def graded_results(task: AcceptanceTask, verifier_dir: Path) -> dict[str, bool] | None:
    """ACC-18: per graded test (`f2p:<id>`, `p2p:<id>`) whether it passed; None without per-test results."""
    path = verifier_dir / "report.json"
    if not path.is_file():
        return None
    report = read_json(path)
    # Upstream's report marks each graded test PASSED or NOT_FOUND (failed or missing).
    results = {f"f2p:{t}": report["fail_to_pass"].get(t) == "PASSED" for t in task.f2p}
    return results | {f"p2p:{t}": report["pass_to_pass"].get(t) == "PASSED" for t in task.p2p}
