"""Run a benchmark adapter's acceptance checks (its spec's "Acceptance" section) on a prepared dataset."""

import argparse
import json
import os
import secrets
import shutil
import subprocess
import tomllib
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
# Harbor and Docker commands as parameters so they can be substituted, per AGENTS.md
HARBOR = ["harbor"]
DOCKER = ["docker"]
LINT_BATCH = 100  # task dirs per `harbor lint` call; Windows caps a command line at 32k characters

# Image checks each spec asks for. SWE-gen-JS builds its images from Dockerfiles without git history, so it has
# none; its "images build" and "baseline fast" checks are the oracle trial itself (a failed build or a healthcheck
# over its 300 s timeout fails the trial).
IMAGE_CHECKS: dict[str, list[str]] = {
    "swe-bench-live-multilang": ["head", "history", "python3", "glibc"],
    "swe-rebench-07-2026": ["head", "history"],
    "swe-bench-promax": ["head", "history", "root"],
    "swe-gen-js": [],
}
# The repo dir inside the image; SWE-rebench's images start in their repo (SRB-5), so no -w there.
WORKDIR: dict[str, str] = {"swe-bench-live-multilang": "/testbed", "swe-bench-promax": "/testbed"}
# Prints one key=value per line. BASE is replaced by the task's base commit.
PROBE = """
g() { git -c safe.directory='*' "$@"; }
echo "head=$(g rev-parse HEAD 2>/dev/null)"
echo "history=$(g rev-list --all --not BASE --count 2>/dev/null)"
echo "python3=$(python3 --version 2>&1 | head -1)"
echo "glibc=$(getconf GNU_LIBC_VERSION 2>&1 | head -1)"
"""
# Commits kept: the gold patch is committed, so only the collect hook's diff against the base can carry it.
COMMIT_GOLD = "\ngit -c safe.directory='*' add -A && git -c safe.directory='*' commit -q -m gold\n"
EXPECTED_REWARD = {"oracle": 1.0, "nop": 0.0, "commit": 1.0}
# lint: Harbor's linter; image: IMAGE_CHECKS; oracle: gold patch; nop: empty patch; commit: committed gold patch.
CHECKS = ("lint", "image", "oracle", "nop", "commit")


@dataclass(frozen=True)
class Task:
    id: str
    dir: Path
    image: str | None  # pulled image; None when Harbor builds it
    base_commit: str | None


@dataclass(frozen=True)
class TrialResult:
    check: str
    reward: float | None
    error: str | None
    env_setup_sec: float | None

    @property
    def ok(self) -> bool:
        return self.reward == EXPECTED_REWARD[self.check]


def load_task(task_dir: Path) -> Task:
    config = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
    image = config.get("environment", {}).get("docker_image")
    if image is None:
        first = (task_dir / "environment" / "Dockerfile").read_text(encoding="utf-8").splitlines()[0]
        # SRB: a one-line `FROM <image>` Dockerfile; SGJ's Dockerfiles build the repo, so there is nothing to pull.
        image = first.removeprefix("FROM ").strip() if first.startswith("FROM ") and len(first.split()) == 2 else None
    base_commit = config.get("metadata", {}).get("base_commit")
    tests_config = task_dir / "tests" / "config.json"
    if base_commit is None and tests_config.exists():
        base_commit = json.loads(tests_config.read_text(encoding="utf-8")).get("base_commit")
    return Task(id=task_dir.name, dir=task_dir, image=image, base_commit=base_commit)


def selected_ids(dataset_dir: Path, split: str) -> list[str]:
    split_file = json.loads((dataset_dir / "split.json").read_text(encoding="utf-8"))
    if split == "all":
        return sorted(split_file["dev"] + split_file["eval"])
    return sorted(split_file[split])


def lint(harbor: list[str], tasks_root: Path, task_ids: list[str]) -> dict[str, list[str]]:
    """Findings per task id; tasks without findings are absent."""
    findings: dict[str, list[str]] = {}
    for start in range(0, len(task_ids), LINT_BATCH):
        batch = [str((tasks_root / task_id).resolve()) for task_id in task_ids[start : start + LINT_BATCH]]
        result = subprocess.run(
            [*harbor, "lint", "--json", *batch], capture_output=True, text=True, encoding="utf-8", env=harbor_env()
        )
        try:
            items = json.loads(result.stdout)
        except json.JSONDecodeError:
            raise SystemExit(f"harbor lint failed: {result.stdout}{result.stderr}")
        for item in items:
            # A finding names a file inside the task dir.
            task_id = Path(item["path"]).resolve().relative_to(tasks_root.resolve()).parts[0]
            findings.setdefault(task_id, []).append(f"{item['rule']}: {item['message']}")
    return findings


def probe_image(docker: list[str], dataset: str, task: Task) -> dict[str, str]:
    """Builds the task's environment image (pulling its base) and reads the facts the image checks judge."""
    assert task.image is not None and task.base_commit is not None
    # The built image, not the base: the Dockerfile may change what the agent sees (SBL-10 strips history).
    build = subprocess.run(
        [*docker, "build", "-q", str(task.dir / "environment")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if build.returncode != 0:
        return {"error": f"docker build exit {build.returncode}: {build.stderr.strip()[-300:]}"}
    image = build.stdout.strip()
    workdir = ["-w", WORKDIR[dataset]] if dataset in WORKDIR else []
    script = PROBE.replace("BASE", task.base_commit)
    command = [*docker, "run", "--rm", "--network", "none", "--entrypoint", "sh", *workdir, image, "-c", script]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    user = subprocess.run(
        [*docker, "image", "inspect", "--format", "{{.Config.User}}", image],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    base = subprocess.run(
        [*docker, "image", "inspect", "--format", "{{.Id}}", task.image],
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout.strip()
    # A FROM-only Dockerfile builds the base itself, which the trials still need.
    if image != base:
        subprocess.run([*docker, "image", "rm", image], capture_output=True)
    if result.returncode != 0:
        return {"error": f"docker run exit {result.returncode}: {result.stderr.strip()[-300:]}"}
    facts = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    facts["user"] = user.stdout.strip()
    return facts


def image_failures(checks: list[str], task: Task, facts: dict[str, str]) -> list[str]:
    if "error" in facts:
        return [facts["error"]]
    failures = []
    if "head" in checks and facts.get("head") != task.base_commit:
        failures.append(f"HEAD {facts.get('head') or 'missing'} != base {task.base_commit}")
    if "history" in checks and facts.get("history") != "0":
        failures.append(f"{facts.get('history') or '?'} commits newer than the base")
    if "python3" in checks and not facts.get("python3", "").startswith("Python 3"):
        failures.append(f"python3: {facts.get('python3')}")
    if "glibc" in checks and not facts.get("glibc", "").startswith("glibc"):
        failures.append(f"not glibc: {facts.get('glibc')}")
    if "root" in checks and facts.get("user") not in ("", "root", "0", "0:0"):
        failures.append(f"user {facts.get('user')}")
    return failures


def harbor_env() -> dict[str, str]:
    # Harbor reads task files without an encoding; on Windows only UTF-8 mode reads them right (facts/harbor.md).
    return {**os.environ, "PYTHONUTF8": "1"}


def run_trial(harbor: list[str], check: str, task_dir: Path, trials_dir: Path) -> TrialResult:
    # The trial name names the Docker Compose projects, which must be unique and lowercase.
    trial_dir = trials_dir / f"{check}-{secrets.token_hex(4)}"
    trial_dir.mkdir(parents=True)
    agent = "oracle" if check in ("oracle", "commit") else "nop"
    config = {
        "trial_name": trial_dir.name,
        "trials_dir": str(trials_dir.resolve()),
        "task": {"path": str(task_dir.resolve())},
        "agent": {"name": agent},
        "environment": {"type": "docker", "delete": True},
    }
    config_path = trial_dir / "harbor-config.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8", newline="\n")
    with (trial_dir / "harbor.log").open("w", encoding="utf-8", newline="\n") as log:
        command = [*harbor, "trials", "start", "-c", str(config_path)]
        subprocess.run(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=harbor_env())
    result_path = trial_dir / "result.json"
    if not result_path.exists():
        return TrialResult(check, None, "no result.json (see harbor.log)", None)
    result = json.loads(result_path.read_text(encoding="utf-8"))
    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    reward = rewards.get("reward")
    error = (result.get("exception_info") or {}).get("exception_type")
    return TrialResult(check, None if reward is None else float(reward), error, env_setup_seconds(result))


def env_setup_seconds(result: dict[str, dict[str, str]]) -> float | None:
    setup = result.get("environment_setup") or {}
    if not setup.get("started_at") or not setup.get("finished_at"):
        return None
    started = datetime.fromisoformat(setup["started_at"].replace("Z", "+00:00"))
    finished = datetime.fromisoformat(setup["finished_at"].replace("Z", "+00:00"))
    return round((finished - started).total_seconds(), 1)


def commit_task_copy(task: Task, out_dir: Path) -> Path:
    """The task with a solve.sh that commits the gold patch after applying it."""
    copy = out_dir / "commit-tasks" / task.id
    shutil.copytree(task.dir, copy)
    solve = copy / "solution" / "solve.sh"
    text = solve.read_text(encoding="utf-8")
    solve.write_text(text.rstrip("\n") + "\n" + COMMIT_GOLD, encoding="utf-8", newline="\n")
    return copy


def remove_task_images(docker: list[str], task: Task) -> None:
    # Pulled task images are GBs each and Harbor removes only those it built; free the disk once the task is done.
    if task.image is not None:
        image_id = subprocess.run(
            [*docker, "image", "inspect", "--format", "{{.Id}}", task.image],
            capture_output=True,
            text=True,
            encoding="utf-8",
        ).stdout.strip()
        if image_id:
            subprocess.run([*docker, "image", "rm", "--force", image_id], capture_output=True)
        return
    # Built images: Harbor removed them, but the build cache (cloned repo, node_modules) stays behind.
    subprocess.run([*docker, "builder", "prune", "--force"], capture_output=True)


def check_task(
    harbor: list[str],
    docker: list[str],
    dataset: str,
    task: Task,
    checks: list[str],
    repeat: int,
    out_dir: Path,
) -> tuple[dict[str, object], list[str]]:
    """The task's facts and rewards, and its failed checks. `checks` are this task's; each trial check runs
    `repeat` times."""
    image_checks = IMAGE_CHECKS[dataset]
    record: dict[str, object] = {"task": task.id}
    failures: list[str] = []
    if "image" in checks and image_checks:
        facts = probe_image(docker, dataset, task)
        record["image"] = facts
        failures += image_failures(image_checks, task, facts)
    trials_dir = out_dir / task.id
    task_dirs = {"oracle": task.dir, "nop": task.dir}
    if "commit" in checks:
        task_dirs["commit"] = commit_task_copy(task, out_dir)
    for check in [c for c in ("oracle", "nop", "commit") if c in checks]:
        trials = [run_trial(harbor, check, task_dirs[check], trials_dir) for _ in range(repeat)]
        record[check] = [{"reward": t.reward, "error": t.error, "env_setup_sec": t.env_setup_sec} for t in trials]
        for number, trial in enumerate(trials, start=1):
            run = f" run {number}" if repeat > 1 else ""
            if not trial.ok:
                failures.append(f"{check}{run} reward {trial.reward} (expected {EXPECTED_REWARD[check]})")
                if trial.error:
                    failures.append(f"{check}{run} error {trial.error}")
        rewards = [t.reward for t in trials]
        if len(set(rewards)) > 1:  # flaky: the same check, different rewards
            failures.append(f"{check} rewards differ: {', '.join(str(r) for r in rewards)}")
    remove_task_images(docker, task)
    return record, failures


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Acceptance checks of a prepared dataset: Harbor lint, image checks, oracle on every selected "
        "task, no-op and committed gold on a sample. Run it while no other run uses Docker: it removes each task's "
        "image when the task is done. E.g. a flaky check: --tasks <ids> --checks oracle --repeat 3."
    )
    parser.add_argument("dataset", choices=sorted(IMAGE_CHECKS))
    parser.add_argument("--split", choices=["all", "dev", "eval"], default="all")
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--sample", type=int, default=3, help="no-op and commit checks on the first N tasks")
    parser.add_argument("--tasks", nargs="+", help="only these task ids (of the selected split)")
    parser.add_argument(
        "--checks", nargs="+", choices=CHECKS, default=list(CHECKS), help="only these checks (default: all)"
    )
    parser.add_argument("--repeat", type=int, default=1, help="run each oracle, nop and commit check N times")
    args = parser.parse_args()
    if args.repeat < 1:
        raise SystemExit(f"--repeat must be at least 1, got {args.repeat}")

    dataset_dir = REPO / "datasets" / args.dataset
    if not (dataset_dir / "split.json").exists():
        raise SystemExit(f"{dataset_dir} is not prepared: run `uv run evalharness prepare {args.dataset}` first")
    task_ids = selected_ids(dataset_dir, args.split)
    if args.tasks:
        unknown = sorted(set(args.tasks) - set(task_ids))
        if unknown:
            raise SystemExit(f"not in the {args.split} split: {', '.join(unknown)}")
        task_ids = [t for t in task_ids if t in args.tasks]
    tasks = [load_task(dataset_dir / "tasks" / task_id) for task_id in task_ids]
    if IMAGE_CHECKS[args.dataset]:
        missing = [t.id for t in tasks if t.image is None or t.base_commit is None]
        if missing:
            raise SystemExit(f"no image or base commit found for {', '.join(missing)}")
    out_dir = REPO / "runs" / f"acceptance-{args.dataset}-{datetime.now():%Y%m%d-%H%M%S}"
    out_dir.mkdir(parents=True)
    print(f"{len(tasks)} tasks ({args.split}), output in {out_dir}")

    lint_findings: dict[str, list[str]] = {}
    if "lint" in args.checks:
        lint_findings = lint(HARBOR, dataset_dir / "tasks", [t.id for t in tasks])
        print(f"lint: {len(lint_findings)} tasks with findings", flush=True)

    failed: list[str] = []
    with ThreadPoolExecutor(args.concurrency) as pool:
        futures = [
            pool.submit(
                check_task,
                HARBOR,
                DOCKER,
                args.dataset,
                task,
                # nop and commit only on the sample
                [c for c in args.checks if index < args.sample or c not in ("nop", "commit")],
                args.repeat,
                out_dir,
            )
            for index, task in enumerate(tasks)
        ]
        for done, future in enumerate(as_completed(futures), start=1):
            record, failures = future.result()
            task_id = str(record["task"])
            failures += [f"lint {finding}" for finding in lint_findings.get(task_id, [])]
            record["failures"] = failures
            with (out_dir / "acceptance.jsonl").open("a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(record) + "\n")
            print(f"[{done}/{len(tasks)}] {task_id}: {'; '.join(failures) or 'ok'}", flush=True)
            if failures:
                failed.append(task_id)

    print(f"{len(tasks) - len(failed)} of {len(tasks)} tasks pass; failed: {', '.join(sorted(failed)) or 'none'}")


if __name__ == "__main__":
    main()
