"""After the GLM Live run: re-prepare, flaky check, agent re-runs, then Live regrades, with the Docker cleanup loop."""

import argparse
import json
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import yaml
from queue_dev_baselines import TASKLIST, WAIT_SECONDS, evalharness_running, log

from evalharness import EvalHarnessError
from evalharness.attempt import last_attempt_dir
from evalharness.dataset import read_split, write_split
from evalharness.split import Split

REPO = Path(__file__).resolve().parent.parent
LIVE = "swe-bench-live-multilang"
# No `uv sync`: a run that is still going holds .venv/Scripts/evalharness.exe open.
UV_RUN = ["uv", "run", "--no-sync"]
EVALHARNESS = [*UV_RUN, "evalharness"]
# D79: gold fails on our hardware, so their trials are re-run and regraded on more hardware, not here.
HARDWARE_TASKS = {
    "TanStack__router-4629",
    "better-auth__better-auth-4175",
    "puppeteer__puppeteer-14826",
    "maplibre__maplibre-gl-js-6216",
    "taiga-family__taiga-ui-11501",
    "stdlib-js__stdlib-5914",
}
# D80: each failed gold check 3 more times, alone.
FLAKY_ORACLE_TASKS = [
    "grommet__grommet-7712",
    "grommet__grommet-7718",
    "vueuse__vueuse-5336",
    "formbricks__formbricks-6302",
    "nodejs__undici-5000",
]
FLAKY_COMMIT_TASKS = ["Automattic__mongoose-15534"]
DS_PROMAX = "runs/dev-baselines/saturated/deepseek-promax-dev-20261212-120909"
DS_SWE_REBENCH = "runs/archive/.old-baselines/deepseek-swe-rebench-dev-20261212-084221"
DS_LIVE = "runs/archive/.old-baselines/deepseek-live-dev-20261212-170815"
GLM_LIVE_NAME = "glm-live-dev-20261213-230232"
GLM_LIVE = f"runs/dev-baselines/{GLM_LIVE_NAME}"
# Q-V6, D83: its collect failed and it was graded 0.0 without an error, so only a re-run can grade it.
LOST_PATCH = ("angular__angular-c_55ac384__r1",)


@dataclass(frozen=True)
class Step:
    """kind: command (run it), drop (task out of a dataset's split), move (finished run into runs/dev-baselines),
    rerun (mark trials, then resume the run), regrade (mark trials, then regrade the run)."""

    kind: str
    command: tuple[str, ...] = ()
    target: str = ""
    task: str = ""
    extra: tuple[str, ...] = ()


def acceptance(check: str, tasks: list[str]) -> Step:
    command = [*UV_RUN, "python", "scripts/acceptance.py", LIVE, "--split", "dev", "--concurrency", "1"]
    return Step("command", (*command, "--checks", check, "--repeat", "3", "--tasks", *tasks))


STEPS: list[Step] = [
    # The GLM run's leftovers go first, so the flaky check later starts on a clean machine.
    Step("command", (*UV_RUN, "python", "scripts/cleanup_docker.py", "--running", "--images")),
    Step("move", target=GLM_LIVE_NAME),  # D86
    # D78, D75: before the re-prepare, which checks the split against the kept tasks (SPLIT-7).
    Step("drop", target=LIVE, task="camunda__camunda-modeler-5121"),
    Step("command", (*EVALHARNESS, "prepare", LIVE)),  # D77, D81, D83
    Step("command", (*EVALHARNESS, "prepare", "deepswe")),  # D83, D85
    Step("command", (*EVALHARNESS, "prepare", "swe-rebench-07-2026")),  # D83
    Step("command", (*EVALHARNESS, "prepare", "swe-bench-promax")),  # D83
    # D80: alone, before anything else loads the machine; a dropped task shrinks the later steps by hand.
    acceptance("oracle", FLAKY_ORACLE_TASKS),
    acceptance("commit", FLAKY_COMMIT_TASKS),
    # DS first: its G7 headroom decides the sources (D70).
    Step("rerun", target=DS_PROMAX, extra=LOST_PATCH),
    Step("rerun", target=DS_SWE_REBENCH),
    Step("rerun", target=DS_LIVE),
    Step("rerun", target=GLM_LIVE),
    # D77, D81: graded again under the TTY verifier and the 3000 s timeout.
    Step("regrade", target=DS_LIVE),
    Step("regrade", target=GLM_LIVE),
    Step("command", (*UV_RUN, "python", "scripts/cleanup_docker.py", "--images")),
]


def split_tasks(repo: Path, run_dir: Path) -> set[str]:
    """The tasks a resume or regrade of the run plans (EXEC-1): its setup's split of the dataset as prepared."""
    setup = yaml.safe_load((run_dir / "setup.yaml").read_text(encoding="utf-8"))
    return set(read_split(repo / "datasets" / setup["dataset"]).task_ids(setup["split"]))


def prepared_at(repo: Path, run_dir: Path) -> float:
    """When the run's dataset was last prepared: prepare writes index.jsonl last (PREP-10)."""
    setup = yaml.safe_load((run_dir / "setup.yaml").read_text(encoding="utf-8"))
    return (repo / "datasets" / setup["dataset"] / "index.jsonl").stat().st_mtime


def graded_before_prepare(trial_dir: Path, prepared: float) -> bool:
    """The last attempt ended before the dataset was prepared, so its verifier was the old one. harbor.log is written
    throughout every attempt, run or regrade; a regrade attempt copies the source's times into result.json."""
    attempt = last_attempt_dir(trial_dir)
    return attempt is not None and (attempt / "harbor.log").stat().st_mtime < prepared


def error_class(outcome_file: Path) -> str | None:
    error = json.loads(outcome_file.read_text(encoding="utf-8"))["error"]
    return None if error is None else error.split(":")[0]


def set_aside(outcome_file: Path) -> None:
    """EXEC-21: a trial without outcome.json is selected; earlier copies are kept, never overwritten."""
    target = outcome_file.with_name("outcome.old.json")
    number = 2
    while target.exists():
        target = outcome_file.with_name(f"outcome.old.{number}.json")
        number += 1
    outcome_file.rename(target)


def mark_reruns(repo: Path, run_dir: Path, extra: tuple[str, ...]) -> list[str]:
    """D82: every error but a verifier error is re-run with the agent; verifier errors are regraded (EXEC-22). Extra
    trials only while still graded by the old dataset, so a restart doesn't re-run them twice."""
    planned = split_tasks(repo, run_dir)
    prepared = prepared_at(repo, run_dir)
    marked = []
    for outcome_file in sorted(run_dir.glob("trials/*/outcome.json")):
        trial_dir = outcome_file.parent
        task = trial_dir.name.rsplit("__r", 1)[0]
        if task not in planned or task in HARDWARE_TASKS:
            continue
        failed_by_infra = error_class(outcome_file) not in (None, "verifier")
        if failed_by_infra or (trial_dir.name in extra and graded_before_prepare(trial_dir, prepared)):
            set_aside(outcome_file)
            marked.append(trial_dir.name)
    return marked


def mark_regrades(repo: Path, run_dir: Path) -> list[str]:
    """Every graded trial (passed, failed or a verifier error, EXEC-22) whose verifier predates the re-prepare."""
    planned = split_tasks(repo, run_dir)
    prepared = prepared_at(repo, run_dir)
    marked = []
    for outcome_file in sorted(run_dir.glob("trials/*/outcome.json")):
        trial_dir = outcome_file.parent
        task = trial_dir.name.rsplit("__r", 1)[0]
        if task not in planned or task in HARDWARE_TASKS:
            continue
        if error_class(outcome_file) in (None, "verifier") and graded_before_prepare(trial_dir, prepared):
            set_aside(outcome_file)
            marked.append(trial_dir.name)
    return marked


def drop_from_split(repo: Path, dataset: str, task: str) -> None:
    """D75: a hand edit of the dev list; the other tasks keep their role. Already gone is fine (a restart)."""
    dataset_dir = repo / "datasets" / dataset
    split = read_split(dataset_dir)
    if task in split.eval:
        raise EvalHarnessError(f"{task} is an eval task of {dataset}; only dev drops are planned")
    if task in split.dev:
        write_split(
            dataset_dir, Split(split.dev_fraction, split.seed, tuple(t for t in split.dev if t != task), split.eval)
        )


def move_run(repo: Path, name: str) -> None:
    """D86: a finished dev baseline moves to runs/dev-baselines/. Already there is fine (a restart)."""
    source = repo / "runs" / name
    target = repo / "runs" / "dev-baselines" / name
    if target.is_dir():
        return
    if not source.is_dir():
        raise EvalHarnessError(f"run dir {name} is neither in runs/ nor in runs/dev-baselines/")
    shutil.move(source, target)


def run_step(repo: Path, step: Step, evalharness: list[str]) -> int:
    if step.kind == "command":
        return subprocess.run(list(step.command), cwd=repo).returncode
    if step.kind == "drop":
        drop_from_split(repo, step.target, step.task)
        return 0
    if step.kind == "move":
        move_run(repo, step.target)
        return 0
    run_dir = repo / step.target
    if step.kind == "rerun":
        marked = mark_reruns(repo, run_dir, step.extra)
        log(f"{len(marked)} trials to re-run: {' '.join(marked)}")
        return subprocess.run([*evalharness, "run", step.target], cwd=repo).returncode  # EXEC-12
    marked = mark_regrades(repo, run_dir)
    log(f"{len(marked)} trials to regrade")
    return subprocess.run([*evalharness, "regrade", step.target], cwd=repo).returncode  # EXEC-21


def describe(step: Step) -> str:
    if step.kind == "command":
        return " ".join(step.command)
    return f"{step.kind} {step.target} {step.task}".strip()


def run_queue(
    repo: Path,
    steps: list[Step],
    first: int,
    last: int,
    cleanup_command: list[str],
    tasklist: list[str],
    wait_seconds: float,
    evalharness: list[str],
) -> int:
    """The cleanup loop runs from the start, while waiting too, and is stopped however the queue ends."""
    (repo / "runs").mkdir(exist_ok=True)
    cleanup_log = (repo / "runs" / f"cleanup-{time.strftime('%Y%m%d-%H%M%S')}.log").open(
        "w", encoding="utf-8", newline="\n"
    )
    cleanup = subprocess.Popen(cleanup_command, cwd=repo, stdout=cleanup_log, stderr=subprocess.STDOUT)
    log(f"cleanup loop started (pid {cleanup.pid}), output in {cleanup_log.name}")
    try:
        while evalharness_running(tasklist):
            log("waiting for the current run to end")
            time.sleep(wait_seconds)
        for number, step in enumerate(steps, start=1):
            if number < first or number > last:
                continue
            log(f"step {number}/{len(steps)} start: {describe(step)}")
            try:
                code = run_step(repo, step, evalharness)
            except EvalHarnessError as exc:
                log(f"step {number}/{len(steps)} failed: {exc}")
                code = 1
            log(f"step {number}/{len(steps)} exit {code}")
            if code != 0:
                log(f"stopped: fix the failure, then start again with --from {number}")
                return 1
        log("all steps done")
        return 0
    finally:
        cleanup.terminate()
        cleanup.wait()
        cleanup_log.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Start with `uv run --no-sync python scripts/queue_dev_rerun_regrade.py`. Steps 1-13 take ~12 h, "
        "the regrades 14-15 ~16 h. Steps: "
        + "; ".join(f"{number}: {describe(step)}" for number, step in enumerate(STEPS, start=1))
    )
    parser.add_argument("--from", dest="first", type=int, default=1, help="first step to run (after a failure)")
    parser.add_argument("--to", dest="last", type=int, default=len(STEPS), help="last step to run")
    args = parser.parse_args()
    # This interpreter, not `uv run`: terminating uv on Windows could leave the loop's python running.
    cleanup_command = [sys.executable, "scripts/cleanup_docker_loop.py"]
    return run_queue(REPO, STEPS, args.first, args.last, cleanup_command, TASKLIST, WAIT_SECONDS, EVALHARNESS)


if __name__ == "__main__":
    sys.exit(main())
