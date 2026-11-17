"""Plan a run (config, tasks, Pi agent dir, Harbor layers), execute its trials, then grade and report."""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from evalharness import EvalHarnessError, pi_dir
from evalharness.benchmark import Benchmark, GradeContext
from evalharness.benchmarks import get_benchmark
from evalharness.config import Agent, Run, load_agent, load_env_file
from evalharness.harbor import TrialRunner, run_trial, validate_layers, write_layer
from evalharness.images import DockerImageCache
from evalharness.pi_agent import PI_AGENT
from evalharness.pi_runtime import ensure_runtime, mount, read_manifest
from evalharness.pool import TrialJob, plan_jobs, run_all
from evalharness.splits import Split, check_split_matches, create_split, load_split, save_split, split_path
from evalharness.stages import GRADES_FILE, PLAN_FILE, TRIALS_FILE, collect, read_rows, report, write_rows
from evalharness.tasks import TaskInfo, cache_dir, prepare, select

Log = Callable[[str], None]
# A benchmark's first run creates its split with these; the split then stays fixed (commit manifests/).
DEV_FRACTION = 0.2
SPLIT_SEED = 0


class RunError(EvalHarnessError):
    pass


@dataclass
class RunPlan:
    run_id: str
    run_dir: Path
    run: Run
    bench: Benchmark
    agent: Agent
    tag: str | None
    tasks: list[TaskInfo]
    jobs: list[TrialJob]
    concurrency: int
    pi_runtime: Path
    warnings: list[str] = field(default_factory=list)

    @property
    def layers(self) -> list[Path]:
        harbor = self.run_dir / "harbor"
        return [harbor / "base.yaml", *([harbor / "user.yaml"] if self.run.harbor else [])]


def plan(run: Run, root: Path, benchmarks: dict[str, Benchmark] | None = None, log: Log = print) -> RunPlan:
    bench = get_benchmark(run.benchmark, *([benchmarks] if benchmarks is not None else []))
    agent = load_agent(run.agent, run.agent_overrides)
    endpoint = agent.endpoint_config
    problems = bench.validate_agent(agent)
    concurrency = run.concurrency or endpoint.max_concurrency
    if concurrency > endpoint.max_concurrency:
        problems.append(
            f"concurrency {concurrency} exceeds endpoint {endpoint.name!r} max_concurrency {endpoint.max_concurrency}"
        )
    if problems:
        raise RunError("The run can't start:\n  " + "\n  ".join(problems))
    runtime = ensure_runtime(root, agent.pi_version, log=log)

    infos = prepare(bench, root, log=log)
    warnings: list[str] = []
    split_tasks = None
    if run.tasks.names is None and run.tasks.split != "all":
        split = ensure_split(root / "manifests", bench, infos, log)
        if warning := check_split_matches(split, [i.name for i in infos]):
            warnings.append(warning)
        split_tasks = split.tasks(run.tasks.split)
    tag = run.filter if run.filter is not None else bench.default_filter
    selected = select(
        infos, split_tasks=split_tasks, tag=tag, sample=run.tasks.sample, seed=run.tasks.seed, names=run.tasks.names
    )
    locked = [t.name for t in selected if t.agent_network == "no-network"]
    networked = [e.resolved_name for e in agent.extensions if e.needs_network]
    if locked and networked:
        raise RunError(
            f"Extensions {networked} need network access, but {len(locked)} selected tasks lock the agent's network "
            f"(e.g. {locked[0]})"
        )

    run_id = base_id = f"{run.name}-{datetime.now(UTC):%Y%m%d-%H%M%S}"
    n = 2
    while (root / "runs" / run_id).exists():
        run_id, n = f"{base_id}-{n}", n + 1
    return RunPlan(
        run_id=run_id,
        run_dir=root / "runs" / run_id,
        run=run,
        bench=bench,
        agent=agent,
        tag=tag,
        tasks=selected,
        jobs=plan_jobs(selected, run.attempts),
        concurrency=concurrency,
        pi_runtime=runtime,
        warnings=warnings,
    )


def ensure_split(manifests: Path, bench: Benchmark, infos: list[TaskInfo], log: Log = print) -> Split:
    if split_path(manifests, bench.name, bench.pin).exists():
        return load_split(manifests, bench.name, bench.pin)
    groups = {i.name: i.group for i in infos if i.group}
    split = create_split(bench.name, bench.pin, [i.name for i in infos], DEV_FRACTION, SPLIT_SEED, groups or None)
    path = save_split(split, manifests)
    log(f"created {path} ({len(split.dev)} dev / {len(split.eval)} eval); commit it so the split stays fixed")
    return split


def agent_layer(agent: Agent, agent_dir: Path) -> dict[str, Any]:
    endpoint = agent.endpoint_config
    kwargs = {
        "agent_dir": str(agent_dir),
        "provider": endpoint.name,
        "model": agent.model,
        "thinking": agent.thinking,
        "api_key_env": endpoint.api_key_env,
        "version": agent.pi_version,
        "pi_env": agent.merged_env() or None,
    }
    return {
        "import_path": PI_AGENT,
        # Our agent has no model-connection spec, so Harbor doesn't open the endpoint by itself.
        "extra_allowed_hosts": [endpoint.host],
        "kwargs": {k: v for k, v in kwargs.items() if v is not None},
    }


def write_run_files(p: RunPlan) -> None:
    """Everything a run needs on disk; also what --dry-run produces."""
    p.run_dir.mkdir(parents=True)
    pi_dir.build(p.agent, p.run_dir / "pi-agent")
    base = {
        "trials_dir": str(p.run_dir / "trials"),
        "environment": {"type": "docker", "delete": True, "mounts": [mount(p.pi_runtime)]},
        "agent": agent_layer(p.agent, p.run_dir / "pi-agent"),
    }
    write_layer(base, p.layers[0])
    if p.run.harbor:
        write_layer(p.run.harbor, p.layers[1])
    for job in p.jobs:
        write_layer({"trial_name": job.name}, trial_layer(p, job))
    validate_layers(p.jobs[0].task.path, [*p.layers, trial_layer(p, p.jobs[0])])
    write_rows(p.run_dir / PLAN_FILE, [{"trial": j.name, "task": j.task.name, "attempt": j.attempt} for j in p.jobs])
    snapshot = {
        "run_id": p.run_id,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "benchmark": {"name": p.bench.name, "pin": p.bench.pin, "filter": p.tag},
        "concurrency": p.concurrency,
        "run": p.run.model_dump(mode="json"),
        "agent": p.agent.model_dump(mode="json"),
        "endpoint": p.agent.endpoint_config.model_dump(mode="json"),
        "pi_runtime": read_manifest(p.pi_runtime),
        "tasks": [t.name for t in p.tasks],
    }
    (p.run_dir / "config.yaml").write_text(yaml.safe_dump(snapshot, sort_keys=False), encoding="utf-8")


def trial_layer(p: RunPlan, job: TrialJob) -> Path:
    return p.run_dir / "harbor" / "trials" / f"{job.name}.yaml"


def build_env(env_file: Path | None, api_key_env: str | None = None) -> dict[str, str]:
    """The env file overlaid by the process environment; checks that ``api_key_env`` is set."""
    env = {**load_env_file(env_file), **os.environ}
    if api_key_env and not env.get(api_key_env):
        raise RunError(f"API key env var {api_key_env} is not set (environment or {env_file})")
    return env


def execute(
    p: RunPlan,
    env: dict[str, str],
    *,
    root: Path,
    trial_runner: TrialRunner = run_trial,
    images: DockerImageCache | None = None,
    log: Log = print,
) -> dict[str, Any]:
    for warning in p.warnings:
        log(f"warning: {warning}")
    log(f"run {p.run_id}: {len(p.tasks)} tasks x {p.run.attempts} attempts, {p.concurrency} at a time")

    def run_one(job: TrialJob) -> None:
        code = trial_runner(
            job.task.path, [*p.layers, trial_layer(p, job)], p.run_dir / "logs" / f"{job.name}.log", env
        )
        if code != 0:
            log(f"{job.name}: harbor exited with code {code}, see logs/{job.name}.log")

    interrupted = False
    try:
        run_all(
            p.jobs,
            run_one,
            concurrency=p.concurrency,
            images=images if images is not None else DockerImageCache(log=log),
            prefetch=p.run.prefetch,
            log=log,
        )
    except KeyboardInterrupt:
        interrupted = True
    write_rows(p.run_dir / TRIALS_FILE, collect(p.run_dir))
    if p.bench.grade and not interrupted:
        grade(p.run_dir, p.bench, root=root, env=env, log=log)
    summary = report(p.run_dir, p.bench)
    if interrupted:
        # The summary covers the trials that finished; unfinished ones are error rows.
        log(f"interrupted: {p.run_dir / 'summary.json'} covers the finished trials (not graded)")
        raise KeyboardInterrupt
    return summary


def grade(run_dir: Path, bench: Benchmark, *, root: Path, env: dict[str, str], log: Log = print) -> None:
    """The benchmark's second phase, over all trials once every agent has finished."""
    trials = read_rows(run_dir / TRIALS_FILE)
    log(f"grading {len(trials)} trial(s)")
    ctx = GradeContext(run_dir=run_dir, cache_dir=cache_dir(root, bench), trials=trials, env=env, log=log)
    write_rows(run_dir / GRADES_FILE, bench.grade(ctx))
