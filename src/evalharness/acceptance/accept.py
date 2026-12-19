"""An acceptance run: start, resume or regrade; each task's image pull, trials, evidence and verdict (ACC)."""

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.acceptance.copies import nop_copy, offline_copy
from evalharness.acceptance.entity import (
    GOLD_RUNS,
    AcceptanceDataset,
    AcceptanceTask,
    Commands,
    Evidence,
    TaskResult,
    Trial,
)
from evalharness.acceptance.facts import graded_results, read_task, task_benchmark
from evalharness.acceptance.gates import duplicates
from evalharness.acceptance.probe import read_probe
from evalharness.acceptance.results import append_lines, read_results, write_results
from evalharness.acceptance.trials import lint, pull, remove_images, run_trial
from evalharness.acceptance.verdict import ends_runs, judge
from evalharness.dataset import read_reviewed, read_strata, reviewed_path, tasks_dir
from evalharness.files import write_atomic


def start(benchmark: str, concurrency: int, runs_root: Path, datasets_root: Path, commands: Commands) -> str:
    """ACC-27: a new run on `benchmark`; returns the summary line."""
    dataset = read_dataset(datasets_root, benchmark)
    run_dir = runs_root / f"acceptance-{benchmark}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    run_dir.mkdir(parents=True)
    write_atomic(run_dir / "run.json", json.dumps({"benchmark": benchmark}, indent=2) + "\n")
    check_tasks(list(dataset.tasks), dataset, run_dir, concurrency, commands)
    return write_results(run_dir, dataset)


def resume(run_dir: Path, concurrency: int, datasets_root: Path, commands: Commands) -> str:
    """ACC-16: the tasks without a line, or whose last line is `undecided`, checked again; returns the summary line."""
    dataset = read_dataset(datasets_root, read_run_benchmark(run_dir))
    last = read_results(run_dir)
    todo = [t for t in dataset.tasks if t.id not in last or not last[t.id].finished]
    check_tasks(todo, dataset, run_dir, concurrency, commands)
    return write_results(run_dir, dataset)


def regrade(run_dir: Path, datasets_root: Path, commands: Commands) -> str:
    """ACC-32: every task with a line judged again from its trials' evidence; no pull, trial or Docker call."""
    dataset = read_dataset(datasets_root, read_run_benchmark(run_dir))
    last = read_results(run_dir)
    task_ids = {t.id for t in dataset.tasks}
    for result in last.values():
        if result.task not in task_ids:
            raise EvalHarnessError(f"{run_dir / 'acceptance.jsonl'}: task {result.task} is not in the dataset")
        for trial in result.trials:
            if not trial.dir.is_dir():
                raise EvalHarnessError(f"task {result.task}: trial dir {trial.dir} not found")
    todo = [t for t in dataset.tasks if t.id in last]
    lint_findings = lint(commands, [t.dir for t in todo]) if todo else {}
    results = []
    for number, task in enumerate(todo, start=1):
        findings = lint_findings.get(task.id, [])
        evidence = read_evidence(task, dataset, findings, last[task.id].pull_error, last[task.id].trials)
        results.append(replace(judge(task, evidence, dataset.reviewed.get(task.id)), regraded=True))
        print_result(number, len(todo), results[-1])
    append_lines(run_dir, results)  # only once every task is regraded, so a failed regrade changes nothing
    return write_results(run_dir, dataset)


def read_dataset(datasets_root: Path, benchmark: str) -> AcceptanceDataset:
    """ACC-28: every task is read and checked before the first trial."""
    dataset_dir = datasets_root / benchmark
    strata = read_strata(dataset_dir)
    tasks = tuple(read_task(task_benchmark(benchmark, s), tasks_dir(dataset_dir) / i) for i, s in strata.items())
    reviewed = read_reviewed(dataset_dir)  # ACC-31
    unknown = sorted(set(reviewed) - set(strata))
    if unknown:
        raise EvalHarnessError(f"{reviewed_path(dataset_dir)}: no such task {', '.join(unknown)}")
    return AcceptanceDataset(benchmark, dataset_dir, tasks, reviewed, duplicates.find(tasks))


def read_run_benchmark(run_dir: Path) -> str:
    try:
        return str(json.loads((run_dir / "run.json").read_text(encoding="utf-8"))["benchmark"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise EvalHarnessError(f"{run_dir / 'run.json'}: not an acceptance run dir ({exc!r})") from exc


def check_tasks(
    todo: list[AcceptanceTask], dataset: AcceptanceDataset, run_dir: Path, concurrency: int, commands: Commands
) -> None:
    """ACC-27, ACC-28: `harbor lint`, then `concurrency` tasks at once; each line kept as its task finishes."""
    lint_findings = lint(commands, [t.dir for t in todo]) if todo else {}
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = []
        for task in todo:
            findings = lint_findings.get(task.id, [])
            futures.append(pool.submit(check_task, task, dataset, findings, run_dir, commands))
        for number, future in enumerate(as_completed(futures), start=1):
            result = future.result()
            append_lines(run_dir, [result])
            print_result(number, len(todo), result)


def check_task(
    task: AcceptanceTask, dataset: AcceptanceDataset, lint_findings: list[str], run_dir: Path, commands: Commands
) -> TaskResult:
    """ACC-5, ACC-28: the image pull, then the trials; the task's images removed at the end."""
    pull_error = pull(commands, task.image)
    trials: tuple[Trial, ...] = ()
    if pull_error is None:
        try:
            trials = run_trials(task, run_dir, commands)
        finally:
            remove_images(commands, task.image)
    evidence = read_evidence(task, dataset, lint_findings, pull_error, trials)
    return judge(task, evidence, dataset.reviewed.get(task.id))


def run_trials(task: AcceptanceTask, run_dir: Path, commands: Commands) -> tuple[Trial, ...]:
    """ACC-6, ACC-7, ACC-28: gold online, no-op, gold offline, one after another, until a trial ends the runs."""
    names = [f"gold-{n}" for n in range(1, GOLD_RUNS + 1)] + ["nop-1"]
    if not task.verifier_offline:  # ACC-6: every online run already had the verifier offline
        names.append("offline-1")
    trials: list[Trial] = []
    for name in names:
        task_dir = trial_task_dir(task, name, run_dir / "task-copies" / task.id)
        trials.append(run_trial(commands, task_dir, run_dir / "trials" / task.id, name))
        if ends_runs(task, tuple(trials)):
            break
    return tuple(trials)


def trial_task_dir(task: AcceptanceTask, name: str, copies_dir: Path) -> Path:
    """ACC-6, ACC-7: the no-op and offline trials run a task copy, the gold ones the task."""
    if name.startswith("nop-"):
        return nop_copy(task, copies_dir / "nop")
    if name.startswith("offline-"):
        return offline_copy(task, copies_dir / "offline")
    return task.dir


def read_evidence(
    task: AcceptanceTask,
    dataset: AcceptanceDataset,
    lint_findings: list[str],
    pull_error: str | None,
    trials: tuple[Trial, ...],
) -> Evidence:
    """ACC-7, ACC-18: with the probe and per-test results, from the no-op trial's dir once it failed as it should."""
    evidence = Evidence(
        lint_findings=tuple(lint_findings),
        duplicates=tuple(dataset.duplicates.get(task.id, [])),
        pull_error=pull_error,
        trials=trials,
        probe=None,
        nop_results=None,
    )
    if evidence.nop is None or not evidence.nop.failed:
        return evidence
    nop_dir = evidence.nop.dir
    return replace(evidence, probe=read_probe(nop_dir), nop_results=graded_results(task, nop_dir / "verifier"))


def print_result(number: int, total: int, result: TaskResult) -> None:
    print(f"[{number}/{total}] {result.task}: {result.verdict}; {'; '.join(result.reasons)}")
