"""Benchmark tasks on disk: materialize once per pin, index them, pick the ones a run uses."""

from __future__ import annotations

import json
import random
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml
from harbor.models.task.config import TaskConfig

from evalharness import EvalHarnessError
from evalharness.benchmark import Benchmark
from evalharness.harbor import harbor_executable

INDEX_FILE = "index.jsonl"
ALL = "all"

# `git add -A` + `diff --cached` also captures new files; `reset` restores the index. Runs as root on a repo
# the image may own as another user, hence safe.directory. git's errors go to model.patch.log.
_GIT = "git -c safe.directory='*'"


class TaskError(EvalHarnessError):
    pass


@dataclass(frozen=True)
class TaskInfo:
    name: str
    path: Path
    group: str = ""
    images: list[str] = field(default_factory=list)  # pulled ahead of the trial, removed after the task's last one
    agent_network: str = "public"
    tags: list[str] = field(default_factory=list)


def cache_dir(root: Path, bench: Benchmark) -> Path:
    return root / ".cache" / "tasks" / bench.cache_key


def prepare(bench: Benchmark, root: Path, *, force: bool = False, log=print) -> list[TaskInfo]:
    """The index is written last, so its presence means the tasks are complete."""
    base = cache_dir(root, bench)
    index = base / INDEX_FILE
    if force and base.exists():
        shutil.rmtree(base)
    if not index.is_file():
        tasks_dir = base / "tasks"
        if tasks_dir.exists():
            shutil.rmtree(tasks_dir)
        tasks_dir.mkdir(parents=True)
        log(f"preparing {bench.name}@{bench.pin} in {base}")
        bench.materialize(base / "work", tasks_dir)
        infos = [_info(bench, d, base / "work") for d in sorted(tasks_dir.iterdir()) if (d / "task.toml").is_file()]
        _check_counts(bench, infos)
        rows = [asdict(i) | {"path": i.path.relative_to(base).as_posix()} for i in infos]
        index.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return load_index(base)


def load_index(base: Path) -> list[TaskInfo]:
    rows = [json.loads(line) for line in (base / INDEX_FILE).read_text(encoding="utf-8").splitlines() if line]
    return [TaskInfo(**(r | {"path": base / r["path"]})) for r in rows]


def _info(bench: Benchmark, task_dir: Path, work_dir: Path) -> TaskInfo:
    config = read_task_config(task_dir)
    return TaskInfo(
        name=task_dir.name,
        path=task_dir,
        group=bench.group(task_dir.name, config),
        images=task_images(task_dir, config),
        agent_network=str(getattr(config.agent.network_mode, "value", config.agent.network_mode) or "public"),
        tags=sorted(bench.tags(task_dir.name, config, work_dir)),
    )


def read_task_config(task_dir: Path) -> TaskConfig:
    """task.toml as Harbor reads it, defaults included."""
    return TaskConfig.model_validate_toml((task_dir / "task.toml").read_text(encoding="utf-8"))


def _check_counts(bench: Benchmark, infos: list[TaskInfo]) -> None:
    if len(infos) != bench.expected_tasks:
        raise TaskError(f"Expected {bench.expected_tasks} {bench.name} tasks, found {len(infos)}")
    for tag, expected in bench.expected_tags.items():
        found = sum(tag in i.tags for i in infos)
        if found != expected:
            raise TaskError(f"Expected {expected} {bench.name} tasks tagged {tag!r}, found {found}")


def task_images(task_dir: Path, config: TaskConfig) -> list[str]:
    """Every image a trial of this task pulls: the environment's (or its Dockerfile's base), the separate
    verifier's, and compose sidecars'."""
    images = [config.environment.docker_image or dockerfile_base(task_dir / "environment" / "Dockerfile")]
    if config.verifier.environment is not None:
        images.append(config.verifier.environment.docker_image)
    compose = task_dir / "environment" / "docker-compose.yaml"
    if compose.is_file():
        services = (yaml.safe_load(compose.read_text(encoding="utf-8")) or {}).get("services") or {}
        images += [svc.get("image") for svc in services.values() if isinstance(svc, dict)]
    return list(dict.fromkeys(i for i in images if i))


def dockerfile_base(dockerfile: Path) -> str | None:
    if not dockerfile.is_file():
        return None
    match = re.search(r"^\s*FROM\s+(?:--\S+\s+)*(\S+)", dockerfile.read_text(encoding="utf-8"), re.MULTILINE | re.I)
    return match[1] if match else None


def select(
    infos: list[TaskInfo],
    *,
    split_tasks: list[str] | None,
    tag: str | None,
    sample: int | None,
    seed: int,
    names: list[str] | None = None,
) -> list[TaskInfo]:
    """Explicit names win; otherwise split -> tag filter -> seeded sample. The result is sorted by name."""
    by_name = {i.name: i for i in infos}
    if names is not None:
        missing = [n for n in names if n not in by_name]
        if missing:
            raise TaskError(f"Unknown tasks: {missing[:5]}{'...' if len(missing) > 5 else ''}")
        return [by_name[n] for n in sorted(names)]
    pool = sorted(by_name) if split_tasks is None else sorted(n for n in split_tasks if n in by_name)
    if tag not in (None, ALL):
        pool = [n for n in pool if tag in by_name[n].tags]
    if sample is not None and sample < len(pool):
        pool = sorted(random.Random(seed).sample(pool, sample))
    if not pool:
        raise TaskError("No tasks selected")
    return [by_name[n] for n in pool]


def git_checkout(url: str, commit: str, dest: Path, sparse: list[str] | None = None) -> None:
    """Shallow checkout of ``commit``; ``sparse`` limits it to those paths."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    steps = [["init", "-q"], ["remote", "add", "origin", url]]
    if sparse:
        steps.append(["sparse-checkout", "set", "--no-cone", *sparse])
    steps += [["fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", commit], ["checkout", "-q", "FETCH_HEAD"]]
    for args in steps:
        run(["git", *args], dest, f"git {' '.join(args)}")


def harbor_download(dataset: str, dest: Path) -> Path:
    """``harbor download`` a registry dataset; returns the directory holding its task dirs."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    run([harbor_executable(), "download", dataset, "--export", "-o", str(dest)], dest, f"harbor download {dataset}")
    return dest / dataset.split("@")[0].split("/")[-1]


def run(args: list[str], cwd: Path, what: str) -> str:
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise TaskError(f"{what} failed:\n{(result.stderr or result.stdout).strip()[-4000:]}")
    return result.stdout


def patch_collect_command(repo_dirs: str) -> str:
    """A [[verifier.collect]] command: the agent's diff of the first git repo in ``repo_dirs`` (shell words) goes
    to /logs/artifacts/model.patch, git's errors to model.patch.log; both are collected as artifacts."""
    return (
        "mkdir -p /logs/artifacts; repo=; "
        f'for d in {repo_dirs}; do repo=$({_GIT} -C "$d" rev-parse --show-toplevel 2>/dev/null) && break; done; '
        f'[ -n "$repo" ] || {{ echo "no git repo in {repo_dirs}" > /logs/artifacts/model.patch.log; exit 1; }}; '
        'cd "$repo" || exit 1; '
        f"{{ {_GIT} add -A && {_GIT} diff --cached --binary > /logs/artifacts/model.patch; status=$?; "
        f"{_GIT} reset -q; }} 2> /logs/artifacts/model.patch.log; "
        "wc -c < /logs/artifacts/model.patch; exit $status"
    )


def captured_patch(trial_dir: Path) -> Path:
    """Where Harbor puts the collected /logs/artifacts/model.patch in a trial dir."""
    conventional = trial_dir / "artifacts" / "logs" / "artifacts" / "model.patch"
    mounted = trial_dir / "artifacts" / "model.patch"  # environments that bind-mount /logs/artifacts
    return mounted if not conventional.exists() and mounted.exists() else conventional
