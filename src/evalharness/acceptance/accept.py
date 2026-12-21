"""An acceptance run: start, resume or regrade; each task's image pull, trials, evidence and verdict (ACC)."""

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.acceptance.docker_cli import pull, remove_images
from evalharness.acceptance.entity import (
    AcceptanceDataset,
    AcceptanceTask,
    Evidence,
    TaskResult,
    Trial,
)
from evalharness.acceptance.facts import read_task, task_benchmark
from evalharness.acceptance.harbor_cli import lint, run_trial
from evalharness.acceptance.probe import nop_copy, read_head
from evalharness.acceptance.results import append_lines, read_results, write_results
from evalharness.acceptance.verdict import judge
from evalharness.dataset import read_strata, tasks_dir
from evalharness.files import write_atomic

GOLD_RUNS = 4  # ACC-6
NOP_RUNS = 4  # ACC-7
# ACC-28: every run a task needs, in the order they run: gold, then the no-op.
RUN_NAMES = tuple(f"gold-{n}" for n in range(1, GOLD_RUNS + 1)) + tuple(f"nop-{n}" for n in range(1, NOP_RUNS + 1))


def start(
    benchmark: str, concurrency: int, runs_root: Path, datasets_root: Path, harbor: list[str], docker: list[str]
) -> str:
    """ACC-27: a new run on `benchmark`; returns the summary line."""
    dataset = read_dataset(datasets_root, benchmark)
    run_dir = runs_root / f"acceptance-{benchmark}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    run_dir.mkdir(parents=True)
    write_atomic(run_dir / "run.json", json.dumps({"benchmark": benchmark}, indent=2) + "\n")
    check_tasks(list(dataset.tasks), run_dir, concurrency, harbor, docker, {})
    return write_results(run_dir, dataset)


def resume(run_dir: Path, concurrency: int, datasets_root: Path, harbor: list[str], docker: list[str]) -> str:
    """ACC-16: the tasks without a line or with runs left, continued; returns the summary line."""
    dataset = read_dataset(datasets_root, read_run_benchmark(run_dir))
    last = read_results(run_dir)
    todo = [t for t in dataset.tasks if t.id not in last or has_runs_left(last[t.id])]
    done = {t.id: kept_trials(last[t.id]) for t in todo if t.id in last}
    check_tasks(todo, run_dir, concurrency, harbor, docker, done)
    return write_results(run_dir, dataset)


def regrade(run_dir: Path, datasets_root: Path, harbor: list[str]) -> str:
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
    lint_findings = lint(harbor, [t.dir for t in todo]) if todo else {}
    results = []
    for number, task in enumerate(todo, start=1):
        findings = lint_findings.get(task.id, [])
        evidence = read_evidence(findings, last[task.id].pull_error, last[task.id].trials)
        results.append(replace(judge(task, evidence), regraded=True))
        print_result(number, len(todo), results[-1])
    append_lines(run_dir, results)  # only once every task is regraded, so a failed regrade changes nothing
    return write_results(run_dir, dataset)


def read_dataset(datasets_root: Path, benchmark: str) -> AcceptanceDataset:
    """ACC-28: every task is read and checked before the first trial."""
    dataset_dir = datasets_root / benchmark
    strata = read_strata(dataset_dir)
    tasks = tuple(read_task(task_benchmark(benchmark, s), tasks_dir(dataset_dir) / i) for i, s in strata.items())
    return AcceptanceDataset(benchmark, dataset_dir, tasks)


def read_run_benchmark(run_dir: Path) -> str:
    try:
        return str(json.loads((run_dir / "run.json").read_text(encoding="utf-8"))["benchmark"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise EvalHarnessError(f"{run_dir / 'run.json'}: not an acceptance run dir ({exc!r})") from exc


def has_runs_left(result: TaskResult) -> bool:
    """ACC-16: `undecided`, or a `pass` that lacks a run the current rules need; a `drop` is final."""
    names = {t.name for t in result.trials}
    return result.verdict == "undecided" or (result.verdict == "pass" and any(n not in names for n in RUN_NAMES))


def kept_trials(result: TaskResult) -> tuple[Trial, ...]:
    """ACC-16: the runs that got a reward stay; one that ended in an error runs again."""
    return tuple(t for t in result.trials if t.outcome == "reward")


def check_tasks(
    todo: list[AcceptanceTask],
    run_dir: Path,
    concurrency: int,
    harbor: list[str],
    docker: list[str],
    done: dict[str, tuple[Trial, ...]],
) -> None:
    """ACC-27, ACC-28: `harbor lint`, then `concurrency` tasks at once; each line kept as its task finishes."""
    lint_findings = lint(harbor, [t.dir for t in todo]) if todo else {}
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = []
        for task in todo:
            findings = lint_findings.get(task.id, [])
            trials = done.get(task.id, ())
            futures.append(pool.submit(check_task, task, findings, run_dir, harbor, docker, trials))
        for number, future in enumerate(as_completed(futures), start=1):
            result = future.result()
            append_lines(run_dir, [result])
            print_result(number, len(todo), result)


def check_task(
    task: AcceptanceTask,
    lint_findings: list[str],
    run_dir: Path,
    harbor: list[str],
    docker: list[str],
    done: tuple[Trial, ...],
) -> TaskResult:
    """ACC-5, ACC-28: the image pull, then the runs not `done`; the task's images removed at the end."""
    static = judge(task, read_evidence(lint_findings, None, ()))
    if static.verdict == "drop":  # ACC-28: the task files alone drop it, so it runs nothing
        return static
    pull_error = pull(docker, task.image)
    trials: tuple[Trial, ...] = ()
    if pull_error is None:
        try:
            trials = run_trials(task, run_dir, harbor, done)
        finally:
            remove_images(docker, task.image)
    return judge(task, read_evidence(lint_findings, pull_error, trials))


def run_trials(task: AcceptanceTask, run_dir: Path, harbor: list[str], done: tuple[Trial, ...]) -> tuple[Trial, ...]:
    """ACC-6, ACC-7, ACC-16, ACC-28: gold, then the no-op, one after another, until the task is no longer a `pass`;
    a run `done` already is kept, not run again."""
    kept = {t.name: t for t in done}
    trials: list[Trial] = []
    for name in RUN_NAMES:
        if name in kept:
            trials.append(kept[name])
        else:
            # ACC-29: the no-op runs use a task copy.
            is_gold = name.startswith("gold-")
            task_dir = task.dir if is_gold else nop_copy(task, run_dir / "task-copies" / task.id / "nop")
            trials.append(run_trial(harbor, task_dir, run_dir / "trials" / task.id, name))
        # ACC-28: a drop or an undecided ends the runs: every later run would fail the same way or decide nothing.
        if judge(task, read_evidence([], None, tuple(trials))).verdict != "pass":
            break
    return tuple(trials)


def read_evidence(lint_findings: list[str], pull_error: str | None, trials: tuple[Trial, ...]) -> Evidence:
    """ACC-5, ACC-7: with the HEAD the first no-op run printed, once it failed as it should."""
    nops = [t for t in trials if t.kind == "nop"]
    head = read_head(nops[0].dir) if nops and nops[0].failed else None
    return Evidence(lint_findings=tuple(lint_findings), pull_error=pull_error, trials=trials, head=head)


def print_result(number: int, total: int, result: TaskResult) -> None:
    print(f"[{number}/{total}] {result.task}: {result.verdict}; {'; '.join(result.reasons)}")
