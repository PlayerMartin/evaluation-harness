"""A run's result files: acceptance.jsonl, accepted.json and the drops in excluded.json (ACC-15, ACC-16, ACC-32)."""

import json
from pathlib import Path, PureWindowsPath
from typing import cast

from evalharness import EvalHarnessError
from evalharness.acceptance.entity import AcceptanceDataset, Outcome, Probe, TaskResult, Trial, Verdict
from evalharness.acceptance.gates import gold, image, nop
from evalharness.dataset import read_excluded, write_excluded
from evalharness.files import write_atomic

# ACC-15: as accepted.json and the summary list them.
VERDICTS: tuple[Verdict, ...] = ("pass", "drop", "review", "undecided")
DROP_REASONS = (image.UNAVAILABLE, gold.FAILS, nop.PASSES)  # ACC-3: what a drop writes to excluded.json


def append_lines(run_dir: Path, results: list[TaskResult]) -> None:
    with (run_dir / "acceptance.jsonl").open("a", encoding="utf-8", newline="\n") as lines:
        lines.write("".join(json.dumps(r.to_line()) + "\n" for r in results))


def read_results(run_dir: Path) -> dict[str, TaskResult]:
    """Each task's last line in acceptance.jsonl."""
    path = run_dir / "acceptance.jsonl"
    if not path.is_file():
        return {}
    results = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        try:
            result = read_result(json.loads(line), run_dir)
        except (ValueError, KeyError, TypeError) as exc:
            raise EvalHarnessError(f"{path}:{number}: invalid line ({exc})") from exc
        results[result.task] = result
    return results


def read_result(line: dict, run_dir: Path) -> TaskResult:
    task_id = str(line["task"])
    reviewed = line.get("reviewed")
    probe = line.get("probe")
    return TaskResult(
        task=task_id,
        verdict=cast(Verdict, line["verdict"]),
        reasons=tuple(line["reasons"]),
        reviewed=str(reviewed["reason"]) if reviewed else None,
        reviewed_reasons=tuple(reviewed["reasons"]) if reviewed else (),
        pull_error=line.get("pull_error"),
        trials=tuple(read_trial(entry, run_dir / "trials" / task_id) for entry in line.get("trials", [])),
        probe=read_probe_line(probe) if probe else None,
        regraded=bool(line.get("regraded", False)),
    )


def read_trial(entry: dict, trials_dir: Path) -> Trial:
    # ACC-32: where the trial is in the run dir now; the line's path may be from before a move, and from Windows.
    trial_dir = trials_dir / PureWindowsPath(str(entry["dir"])).name
    outcome = cast(Outcome, entry["outcome"])
    return Trial(entry["name"], outcome, entry["reward"], entry["error"], trial_dir, entry["verifier_seconds"])


def read_probe_line(probe: dict) -> Probe:
    return Probe(
        head=probe["head"],
        status=tuple(probe["status"]),
        branches=tuple(probe["branches"]),
        glibc=probe["glibc"],
        found=tuple(probe["found"]),
        searched=tuple(probe.get("searched", [])),
    )


def write_results(run_dir: Path, dataset: AcceptanceDataset) -> str:
    """ACC-15: accepted.json from the last line of every task, this session's and earlier ones'; the drops added to
    excluded.json; returns the summary line."""
    last = read_results(run_dir)
    accepted: dict[str, object] = {"pass": sorted(i for i, r in last.items() if r.verdict == "pass")}
    for name in VERDICTS[1:]:
        accepted[name] = {i: list(r.reasons) for i, r in sorted(last.items()) if r.verdict == name}
    write_atomic(run_dir / "accepted.json", json.dumps(accepted, indent=2) + "\n")
    excluded = read_excluded(dataset.dir)
    for task_id, result in last.items():
        if result.verdict == "drop" and task_id not in excluded:
            excluded[task_id] = "; ".join(r for r in result.reasons if r in DROP_REASONS)
    write_excluded(dataset.dir, excluded)
    counts = ", ".join(f"{sum(r.verdict == name for r in last.values())} {name}" for name in VERDICTS)
    return f"accepted {dataset.benchmark}: {counts} of {len(dataset.tasks)} tasks; {run_dir}"
