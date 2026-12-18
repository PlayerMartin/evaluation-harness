"""An acceptance run: every task's gates, verdicts, `accepted.json` and the drops in `excluded.json` (ACC)."""

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.acceptance.facts import graded_results, read_task, task_benchmark
from evalharness.acceptance.gates import (
    definition_reasons,
    duplicates,
    headroom_reasons,
    image_reasons,
    label_reasons,
    parse_probe,
    time_dependent_reasons,
    verdict,
)
from evalharness.acceptance.task import AcceptanceTask
from evalharness.acceptance.trials import (
    Trial,
    lint,
    nop_copy,
    offline_copy,
    pull,
    remove_images,
    run_trial,
)
from evalharness.dataset import read_excluded, read_reviewed, read_strata, reviewed_path, tasks_dir, write_excluded
from evalharness.files import write_atomic

GOLD_RUNS = 4  # ACC-6: online; one more offline
# ACC-3: the reasons a drop writes to excluded.json.
DROP_IMAGE = "Image unavailable (ACC-5)"
DROP_GOLD = "Gold fails (ACC-6)"
DROP_NOP = "No-op passes (ACC-7)"
VERDICTS = ("pass", "drop", "review", "undecided")


@dataclass(frozen=True)
class Context:
    """What every task's check needs besides the task."""

    run_dir: Path
    harbor: list[str]
    docker: list[str]
    environ: dict[str, str]
    lint_findings: dict[str, list[str]]
    reviewed: dict[str, str]
    duplicates: dict[str, list[str]]


def accept(
    benchmark: str | None,
    resume: Path | None,
    concurrency: int,
    runs_root: Path,
    datasets_root: Path,
    harbor: list[str],
    docker: list[str],
    environ: dict[str, str],
) -> str:
    """ACC-27: start a run on `benchmark`, or resume the run dir `resume`; returns the summary line."""
    if concurrency < 1:
        raise EvalHarnessError("--concurrency must be at least 1")
    if resume is not None:
        run_dir = resume
        try:
            benchmark = str(json.loads((run_dir / "run.json").read_text(encoding="utf-8"))["benchmark"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise EvalHarnessError(f"{run_dir / 'run.json'}: not an acceptance run dir ({exc!r})") from exc
    elif benchmark is not None:
        run_dir = runs_root / f"acceptance-{benchmark}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    else:
        raise EvalHarnessError("accept: give a benchmark or --resume <run-dir>")

    # ACC-28: every task is read and checked before the first trial.
    dataset_dir = datasets_root / benchmark
    strata = read_strata(dataset_dir)
    tasks = [read_task(task_benchmark(benchmark, s), tasks_dir(dataset_dir) / i) for i, s in strata.items()]
    reviewed = read_reviewed(dataset_dir)  # ACC-31
    unknown = sorted(set(reviewed) - set(strata))
    if unknown:
        raise EvalHarnessError(f"{reviewed_path(dataset_dir)}: no such task {', '.join(unknown)}")
    finished = finished_tasks(run_dir / "acceptance.jsonl")  # ACC-16
    todo = [t for t in tasks if t.id not in finished]

    run_dir.mkdir(parents=True, exist_ok=True)
    write_atomic(run_dir / "run.json", json.dumps({"benchmark": benchmark}, indent=2) + "\n")
    context = Context(
        run_dir=run_dir,
        harbor=harbor,
        docker=docker,
        environ=environ,
        lint_findings=lint(harbor, [t.dir for t in todo], environ) if todo else {},
        duplicates=duplicates(tasks),
        reviewed=reviewed,
    )
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(check_task, task, context) for task in todo]
        for number, future in enumerate(as_completed(futures), start=1):
            record = future.result()
            with (run_dir / "acceptance.jsonl").open("a", encoding="utf-8", newline="\n") as lines:
                lines.write(json.dumps(record) + "\n")
            print(f"[{number}/{len(todo)}] {record['task']}: {record['verdict']}; {'; '.join(record['reasons'])}")

    # ACC-15: the verdicts of every task, this session's and earlier ones'.
    last = last_records(run_dir / "acceptance.jsonl")
    accepted: dict[str, object] = {"pass": sorted(i for i, r in last.items() if r["verdict"] == "pass")}
    for name in VERDICTS[1:]:
        accepted[name] = {i: r["reasons"] for i, r in sorted(last.items()) if r["verdict"] == name}
    write_atomic(run_dir / "accepted.json", json.dumps(accepted, indent=2) + "\n")
    excluded = read_excluded(dataset_dir)
    for task_id, record in last.items():
        if record["verdict"] == "drop" and task_id not in excluded:
            excluded[task_id] = "; ".join(r for r in record["reasons"] if r in (DROP_IMAGE, DROP_GOLD, DROP_NOP))
    write_excluded(dataset_dir, excluded)
    counts = ", ".join(f"{sum(r['verdict'] == name for r in last.values())} {name}" for name in VERDICTS)
    return f"accepted {benchmark}: {counts} of {len(tasks)} tasks; {run_dir}"


def last_records(path: Path) -> dict[str, dict]:
    """Each task's last line in acceptance.jsonl."""
    if not path.is_file():
        return {}
    records = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        try:
            record = json.loads(line)
            records[str(record["task"])] = record
        except (ValueError, KeyError, TypeError) as exc:
            raise EvalHarnessError(f"{path}:{number}: invalid line ({exc})") from exc
    return records


def finished_tasks(path: Path) -> set[str]:
    """ACC-16: tasks whose last verdict isn't `undecided`."""
    return {task_id for task_id, record in last_records(path).items() if record["verdict"] != "undecided"}


def check_task(task: AcceptanceTask, context: Context) -> dict:
    """ACC-28: the gates of one task, its trials one after another; its images removed at the end."""
    record: dict = {"task": task.id, "trials": []}
    drop: list[str] = []
    undecided: list[str] = []
    review = [f"Invalid task files (ACC-4): {finding}" for finding in context.lint_findings.get(task.id, [])]
    review += definition_reasons(task)
    if task.id in context.duplicates:
        review.append(f"Duplicates (ACC-14): {', '.join(context.duplicates[task.id])}")
    error = pull(context.docker, task.image)
    if error is not None:
        record["pull_error"] = error
        drop.append(DROP_IMAGE)
    else:
        try:
            run_trials(task, context, record, drop, undecided, review)
        finally:
            remove_images(context.docker, task.image)
    # ACC-31: a task kept after a manual review has its review reasons accepted; they stay in the record.
    if task.id in context.reviewed:
        record["reviewed"] = {"reason": context.reviewed[task.id], "reasons": review}
        review = []
    result = verdict(drop, undecided, review)
    return {"task": task.id, "verdict": result.verdict, "reasons": list(result.reasons)} | record


def run_trials(
    task: AcceptanceTask, context: Context, record: dict, drop: list[str], undecided: list[str], review: list[str]
) -> None:
    """ACC-6, 7, 9, 18: gold online, no-op, gold offline; a drop or undecided ends the runs early."""
    trials_dir = context.run_dir / "trials" / task.id
    copies_dir = context.run_dir / "task-copies" / task.id

    def trial(task_dir: Path, name: str) -> Trial | None:
        """The trial if it got a reward; otherwise its reason is recorded and None returned."""
        result = run_trial(context.harbor, task_dir, trials_dir, name, context.environ)
        record["trials"].append({"name": name, **asdict(result), "dir": str(result.dir)})
        if result.outcome == "reward":
            return result
        if result.outcome == "healthcheck":
            review.append(f"Bad image (ACC-5): healthcheck failed in every try of {name}")
        else:
            undecided.append(f"{result.outcome.capitalize()} (ACC-30): {name}: {result.error}")
        return None

    seconds = []
    for number in range(1, GOLD_RUNS + 1):
        gold = trial(task.dir, f"gold-{number}")
        if gold is None:
            return
        if gold.reward != 1.0:
            drop.append(DROP_GOLD)
            return
        seconds.append(gold.verifier_seconds or 0.0)
    review += headroom_reasons(task, seconds)

    nop = trial(nop_copy(task, copies_dir / "nop"), "nop-1")
    if nop is None:
        return
    if nop.reward == 1.0:
        drop.append(DROP_NOP)
        return
    oracle_log = nop.dir / "agent" / "oracle.txt"
    probe = parse_probe(oracle_log.read_text(encoding="utf-8", errors="replace") if oracle_log.is_file() else "")
    record["probe"] = asdict(probe)
    review += image_reasons(task, probe)
    review += time_dependent_reasons(task, probe.found)
    review += label_reasons(task, graded_results(task, nop.dir / "verifier"))

    if task.verifier_offline:  # ACC-6: every online run already had the verifier offline
        return
    offline = trial(offline_copy(task, copies_dir / "offline"), "offline-1")
    if offline is not None and offline.reward != 1.0:
        review.append("Gold needs network (ACC-6)")
