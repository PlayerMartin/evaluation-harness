"""`evalharness run <setup.yaml | run-dir>`: run or resume every trial of a setup (specs/05-execution.md)."""

import shutil
import signal
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.attempt import harbor_config, last_attempt_dir, next_attempt_dir, run_attempt
from evalharness.dataset import check_split, read_index, read_split, tasks_dir
from evalharness.extension import Extension, used_extensions
from evalharness.outcome import read_attempt, trial_record, warnings
from evalharness.pi_agent_dir import build_agent_dir, check_extensions
from evalharness.pi_image import require_pi_image
from evalharness.results import append_log, log_entry, outcome_path, read_records, write_outcome, write_results
from evalharness.run_setup import Setup, load_setup, read_api_key

SETUP_FILE = "setup.yaml"
AGENT_DIR = "pi-agent"


@dataclass(frozen=True)
class Trial:
    task: str
    repetition: int

    @property
    def id(self) -> str:
        return f"{self.task}__r{self.repetition}"  # EXEC-1


@dataclass(frozen=True)
class RunContext:
    """What every attempt of one invocation shares."""

    setup: Setup
    run_dir: Path
    dataset_dir: Path
    pi_image: str
    extensions: list[Extension]
    harbor: list[str]
    env: dict[str, str]


def run(
    target: Path,
    runs_root: Path,
    datasets_root: Path,
    extensions: tuple[Extension, ...],
    env_file: Path,
    harbor: list[str],
    docker: list[str],
    environ: Mapping[str, str],
) -> None:
    """Run a new setup or resume a run dir."""
    resume = target.is_dir()
    # EXEC-11: a resumed run uses its own copy of the setup, never the original file.
    setup = load_setup(target / SETUP_FILE if resume else target)
    if not resume:
        check_extensions(setup, extensions)  # AGENT-6: a resumed run reuses its agent dir
    # SETUP-10, EXEC-18: everything is checked before the run dir or any trial exists.
    key = read_api_key(setup.endpoint.api_key_env, env_file, environ)
    pi_image = require_pi_image(docker)
    if shutil.which(harbor[0]) is None:
        raise EvalHarnessError(f"Harbor command {harbor[0]!r} not found; install the project with `uv sync`")
    dataset_dir = datasets_root / setup.dataset
    trials = plan_trials(setup, dataset_dir)
    task_ids = sorted({t.task for t in trials})
    used = used_extensions(setup, extensions)
    for extension in used:  # AGENT-19
        if extension.check_run is not None:
            extension.check_run(setup, task_ids, docker)

    run_dir = target if resume else new_run_dir(target, setup, runs_root)
    context = RunContext(
        setup=setup,
        run_dir=run_dir,
        dataset_dir=dataset_dir,
        pi_image=pi_image,
        extensions=used,
        harbor=harbor,
        # Harbor reads task files without an encoding; on Windows that would be cp1252, not UTF-8.
        env={**environ, setup.endpoint.api_key_env: key, "PYTHONUTF8": "1"},
    )
    todo = [t for t in trials if not outcome_path(run_dir, t.id).is_file()]  # EXEC-12
    print(f"run {run_dir}: {len(todo)} of {len(trials)} trials to run, {setup.concurrency} at a time")
    interrupted = execute(setup.concurrency, todo, lambda trial, stop: run_trial(context, trial, stop))
    finish(run_dir, runs_root, trials, "resume" if resume else "new", interrupted)


def finish(run_dir: Path, runs_root: Path, trials: list[Trial], invocation: str, interrupted: bool) -> None:
    """EXEC-16, RES-6, RES-10: results are written after every invocation, also an interrupted one."""
    trial_ids = [t.id for t in trials]
    records = read_records(run_dir, trial_ids)
    counts = write_results(run_dir, records, len(trials))
    found = []
    for record in records:
        attempt_dir = last_attempt_dir(run_dir / "trials" / record.trial_id)
        if attempt_dir is not None:
            found += [f"{record.trial_id} {w}" for w in warnings(read_attempt(attempt_dir))]
    time = datetime.now().isoformat(timespec="seconds")
    entry = log_entry(time, run_dir.name, invocation, interrupted, counts, records, found)
    append_log(runs_root, entry)
    print(
        f"{'interrupted' if interrupted else 'finished'} {run_dir}: {counts['passed']} passed, "
        f"{counts['failed']} failed, {counts['error']} error, {entry['no_outcome']} without outcome "
        f"of {counts['trials']} trials"
    )


def plan_trials(setup: Setup, dataset_dir: Path) -> list[Trial]:
    """EXEC-1, EXEC-4: the split's tasks × repetitions, by task id then repetition."""
    index_ids = read_index(dataset_dir)
    split = read_split(dataset_dir)
    check_split(split, index_ids, dataset_dir)  # SPLIT-7
    task_ids = sorted(split.task_ids(setup.split))
    missing = [t for t in task_ids if not (tasks_dir(dataset_dir) / t).is_dir()]
    if missing:  # EXEC-18
        raise EvalHarnessError(f"{len(missing)} task dirs missing in {tasks_dir(dataset_dir)}, e.g. {missing[0]}")
    return [Trial(task, k) for task in task_ids for k in range(1, setup.repetitions + 1)]


def new_run_dir(setup_file: Path, setup: Setup, runs_root: Path) -> Path:
    """SETUP-5, EXEC-10: a new dir per run, with an exact copy of the setup and the built agent dir."""
    run_dir = runs_root / f"{setup.name}-{datetime.now():%Y%m%d-%H%M%S}"
    try:
        run_dir.mkdir(parents=True)
    except FileExistsError as exc:
        raise EvalHarnessError(f"{run_dir} already exists; start the run again in a second") from exc
    shutil.copyfile(setup_file, run_dir / SETUP_FILE)
    build_agent_dir(setup, run_dir / AGENT_DIR)
    return run_dir


def execute(concurrency: int, todo: list[Trial], work: Callable[[Trial, threading.Event], None]) -> bool:
    """EXEC-3: `concurrency` attempts at once, each doing `work`. Returns whether Ctrl-C stopped the run."""
    stop = threading.Event()
    executor = ThreadPoolExecutor(max_workers=concurrency)
    futures = [executor.submit(work, trial, stop) for trial in todo]
    try:
        # On Windows, Ctrl-C can interrupt a sleep but never a wait on a future.
        while not all(f.done() for f in futures):
            time.sleep(0.5)
        for future in futures:
            future.result()
    except KeyboardInterrupt:
        # EXEC-14: the terminal's Ctrl-C also reached every running Harbor, which cancels its trial and removes
        # the containers. A second Ctrl-C would interrupt that cleanup, so it is ignored while we wait.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        stop.set()
        executor.shutdown(wait=True, cancel_futures=True)
        return True
    executor.shutdown(wait=True)
    return False


def run_trial(context: RunContext, trial: Trial, stop: threading.Event) -> None:
    if stop.is_set():
        return
    trial_dir = context.run_dir / "trials" / trial.id
    attempt_dir = next_attempt_dir(trial_dir)
    task_dir = tasks_dir(context.dataset_dir) / trial.task
    agent_dir = context.run_dir / AGENT_DIR
    config = harbor_config(context.setup, task_dir, attempt_dir, agent_dir, context.pi_image, context.extensions)
    try:
        run_attempt(context.harbor, attempt_dir, config, context.env, context.extensions)
    except Exception as exc:  # EXEC-6: without a result.json this becomes a `harbor` infrastructure error
        if attempt_dir.is_dir():
            with (attempt_dir / "harbor.log").open("a", encoding="utf-8") as log:
                log.write(f"\nevalharness: {type(exc).__name__}: {exc}\n")
    files = read_attempt(attempt_dir)
    if stop.is_set() or files.cancelled:  # EXEC-15
        return
    record = trial_record(trial.id, trial.task, files)
    write_outcome(context.run_dir, record)
    print(f"{trial.id} {record.outcome}" + (f" ({record.error})" if record.error else ""))
