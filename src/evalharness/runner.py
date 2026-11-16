"""Run one benchmark x profile: prepare -> select tasks -> Harbor jobs in chunks -> collect.

Each chunk is a separate Harbor job (``runs/<run_id>/jobs/chunk-NNN``). A chunk
is finished when its ``DONE`` marker exists; re-running with ``resume`` skips
finished chunks and lets Harbor resume a half-finished one (same config, same dir).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import yaml

from evalharness import EvalHarnessError
from evalharness.benchmark import (
    Benchmark,
    ChunkContext,
    PrepareContext,
    PreparedDataset,
)
from evalharness.config import RunConfig, load_env_file
from evalharness.harbor import build_job_config, validate_job_config
from evalharness.images import DockerImageCache, ImageCache, NoImageCache
from evalharness.pi_runtime import PiRuntimeError, read_manifest, require_runtime
from evalharness.profile import AgentProfile, load_profile
from evalharness.registry import Registry
from evalharness.results import (
    RunMeta,
    collect_job,
    load_records,
    summarize,
    write_chunk_records,
)
from evalharness.splits import check_split_matches, load_split, subset
from evalharness.workspace import Workspace

HarborRunner = Callable[[Path, dict[str, str]], None]
Log = Callable[[str], None]


class RunError(EvalHarnessError):
    pass


@dataclass
class RunPlan:
    run_id: str
    run_dir: Path
    benchmark: Benchmark
    version: str
    profile: AgentProfile
    profile_hash: str
    prepared: PreparedDataset
    tasks: list[str]
    chunks: list[list[str]]
    pi_runtime: Path
    warnings: list[str] = field(default_factory=list)


def run_harbor_job(config_path: Path, env: dict[str, str]) -> None:
    harbor = _harbor_executable()
    result = subprocess.run([harbor, "jobs", "start", "-c", str(config_path)], check=False, env=env)
    if result.returncode != 0:
        raise RunError(f"harbor exited with code {result.returncode} for {config_path}")


def _harbor_executable() -> str:
    scripts = Path(sys.executable).parent
    for name in ("harbor", "harbor.exe"):
        if (scripts / name).exists():
            return str(scripts / name)
    found = shutil.which("harbor")
    if not found:
        raise RunError("harbor executable not found; install the project with `uv sync`")
    return found


def plan_run(
    cfg: RunConfig,
    ws: Workspace,
    registry: Registry,
    *,
    resume_run_id: str | None = None,
    force_prepare: bool = False,
) -> RunPlan:
    benchmark = registry.get(cfg.benchmark)
    version = cfg.version or benchmark.default_version
    profile = load_profile(cfg.profile)
    errors = benchmark.validate_profile(profile)
    if errors:
        raise RunError("Profile is not usable with this benchmark:\n  " + "\n  ".join(errors))
    warnings: list[str] = []
    try:
        pi_runtime = require_runtime(ws.root, profile.pi_version)
    except PiRuntimeError as exc:
        raise RunError(str(exc)) from exc

    resumed: dict | None = None
    if resume_run_id:
        run_id = resume_run_id
        meta_path = ws.runs / run_id / "run.json"
        if not meta_path.is_file():
            raise RunError(f"Can't resume {run_id!r}: {meta_path} not found")
        resumed = json.loads(meta_path.read_text(encoding="utf-8"))
        started = (resumed.get("benchmark"), resumed.get("version"))
        if started != (benchmark.name, version):
            raise RunError(
                f"Run {run_id} is {started[0]}@{started[1]}, but the config is {benchmark.name}@{version}; can't resume"
            )
        if resumed["profile_hash"] != profile.content_hash():
            raise RunError("Profile (or its extension files) changed since the run started; can't resume")
    else:
        run_id = base_id = f"{cfg.name}-{datetime.now(UTC):%Y%m%d-%H%M%S}"
        n = 2
        while (ws.runs / run_id).exists():
            run_id, n = f"{base_id}-{n}", n + 1
    run_dir = ws.runs / run_id

    prepared = benchmark.prepare(
        PrepareContext(version=version, cache_dir=ws.dataset_cache(benchmark.name, version), force=force_prepare)
    )

    tasks: list[str]
    chunks: list[list[str]]
    if resumed is not None:
        tasks, chunks = resumed["tasks"], resumed["chunks"]
    else:
        tasks, selection_warnings = select_tasks(cfg, ws, benchmark.name, version, prepared)
        warnings += selection_warnings
        size = cfg.chunk_size or len(tasks) or 1
        chunks = [tasks[i : i + size] for i in range(0, len(tasks), size)]

    return RunPlan(
        run_id=run_id,
        run_dir=run_dir,
        benchmark=benchmark,
        version=version,
        profile=profile,
        profile_hash=profile.content_hash(),
        prepared=prepared,
        tasks=tasks,
        chunks=chunks,
        pi_runtime=pi_runtime,
        warnings=warnings,
    )


def select_tasks(
    cfg: RunConfig, ws: Workspace, benchmark: str, version: str, prepared: PreparedDataset
) -> tuple[list[str], list[str]]:
    available = set(prepared.task_names)
    warnings: list[str] = []
    if cfg.tasks is not None:
        missing = [t for t in cfg.tasks if t not in available]
        if missing:
            raise RunError(f"Unknown tasks: {missing[:5]}{'...' if len(missing) > 5 else ''}")
        return list(cfg.tasks), warnings

    if cfg.split == "all":
        pool = sorted(available)
    else:
        split = load_split(ws.manifests, benchmark, version)
        if warning := check_split_matches(split, prepared.task_names):
            warnings.append(warning)
        pool = [t for t in split.tasks(cfg.split) if t in available]

    if cfg.subset is not None:
        pool = subset(pool, cfg.subset.size, cfg.subset.seed)
    if not pool:
        raise RunError("No tasks selected")
    return pool, warnings


def execute(
    plan: RunPlan,
    cfg: RunConfig,
    *,
    harbor: HarborRunner = run_harbor_job,
    image_cache: ImageCache | None = None,
    dry_run: bool = False,
    log: Log = print,
) -> dict:
    plan.run_dir.mkdir(parents=True, exist_ok=True)
    _write_run_meta(plan, cfg)
    env = build_env(cfg.env_file, None if dry_run else plan.profile.api_key_env)
    cache = image_cache or (DockerImageCache(log=log) if cfg.image_cache == "docker" else NoImageCache())
    images = plan.benchmark.task_images(plan.prepared, plan.tasks)
    meta = RunMeta(
        run_id=plan.run_id,
        benchmark=plan.benchmark.name,
        version=plan.version,
        profile=plan.profile.name,
        profile_hash=plan.profile_hash,
        model=plan.profile.model,
    )
    for warning in plan.warnings:
        log(f"warning: {warning}")

    try:
        for index, chunk in enumerate(plan.chunks):
            job_name = f"chunk-{index:03d}"
            job_dir = plan.run_dir / "jobs" / job_name
            done_marker = job_dir / "DONE"
            if done_marker.exists():
                continue

            upcoming = plan.chunks[index + 1 : index + 1 + cfg.prefetch_chunks]
            config = build_job_config(
                benchmark=plan.benchmark,
                profile=plan.profile,
                prepared=plan.prepared,
                task_names=chunk,
                job_name=job_name,
                jobs_dir=plan.run_dir / "jobs",
                repeats=cfg.repeats,
                n_concurrent=cfg.n_concurrent,
                pi_runtime=plan.pi_runtime,
                run_overrides=cfg.harbor,
            )
            validate_job_config(config)
            config_path = plan.run_dir / "configs" / f"{job_name}.yaml"
            config_path.parent.mkdir(parents=True, exist_ok=True)
            config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
            if dry_run:
                log(f"[dry-run] {job_name}: {len(chunk)} tasks -> {config_path}")
                continue

            log(f"{job_name}: {len(chunk)} tasks x {cfg.repeats} repeats")
            cache.wait(images[t] for t in chunk if t in images)
            cache.prefetch(images[t] for c in upcoming for t in c if t in images)
            harbor(config_path, env)
            plan.benchmark.postprocess(
                ChunkContext(
                    run_dir=plan.run_dir,
                    job_dir=job_dir,
                    task_names=chunk,
                    prepared=plan.prepared,
                    version=plan.version,
                    profile=plan.profile,
                    env=env,
                    harbor=harbor,
                    n_concurrent=cfg.n_concurrent,
                    harbor_overrides=cfg.harbor,
                )
            )
            write_chunk_records(plan.run_dir, job_name, collect_job(job_dir, meta, plan.benchmark))
            done_marker.write_text(datetime.now(UTC).isoformat(), encoding="utf-8")
            keep = {images[t] for c in upcoming for t in c if t in images}
            cache.release((images[t] for t in chunk if t in images), keep=keep)
    finally:
        cache.close()

    summary = {"run_id": plan.run_id, "status": "dry_run" if dry_run else "completed"}
    summary |= summarize(load_records(plan.run_dir))
    (plan.run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def build_env(env_file: Path | None, api_key_env: str | None = None) -> dict[str, str]:
    """The env file overlaid by the process environment; checks that ``api_key_env`` is set."""
    env = {**load_env_file(env_file), **os.environ}
    if api_key_env and not env.get(api_key_env):
        raise RunError(f"API key env var {api_key_env} is not set (environment or {env_file})")
    return env


def _write_run_meta(plan: RunPlan, cfg: RunConfig) -> None:
    path = plan.run_dir / "run.json"
    if path.exists():
        return
    meta = {
        "run_id": plan.run_id,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "benchmark": plan.benchmark.name,
        "version": plan.version,
        "profile": plan.profile.name,
        "profile_path": str(plan.profile.source_path),
        "profile_hash": plan.profile_hash,
        "profile_content": plan.profile.model_dump(mode="json"),
        "pi_runtime": read_manifest(plan.pi_runtime),
        "run_config": cfg.model_dump(mode="json"),
        "selection": {
            "split": cfg.split,
            "subset": cfg.subset.model_dump() if cfg.subset else None,
            "explicit_tasks": cfg.tasks is not None,
        },
        "tasks": plan.tasks,
        "chunks": plan.chunks,
    }
    path.write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
