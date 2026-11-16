"""SWE-bench Pro V2 (ScaleAI, 2026-09-22): 642 tasks across 11 repos in Python, Go, JS and TS.

Dataset: https://huggingface.co/datasets/ScaleAI/SWE-bench_Pro
Harness: https://github.com/scaleapi/SWE-bench_Pro-os (``v2/``)

The upstream repo ships the tasks in Harbor format (``v2/tasks/<instance_id>/``), so
``prepare`` uses a sparse checkout of them at a pinned commit and doesn't change them.

Grading follows the upstream protocol:

1. Agent phase: the agent has no network except the model endpoint. ``task.toml`` sets
   ``[agent] network_mode = "no-network"``, and Harbor adds the inference host to the
   allowlist. ``PatchCapturingPi`` saves the agent's diff as ``agent/model.patch``.
   Harbor also runs the verifier in the agent's sandbox: that's ``reward_in_sandbox``.
2. Re-grade (``postprocess``): each trial's patch is applied to a pristine image by
   Harbor's oracle agent, and the unchanged verifier runs there. That's ``reward``, the
   reported score. An empty patch scores 0 without a container.

Versions: ``2.0.0`` (all 642 tasks) and ``2.0.0-hard`` (the 51-task HARD subset).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from evalharness.agents.patch_capture_pi import IMPORT_PATH as PATCH_CAPTURING_PI
from evalharness.agents.patch_capture_pi import PATCH_FILE
from evalharness.core.benchmark import (
    Benchmark,
    ChunkContext,
    PrepareContext,
    PreparedDataset,
)
from evalharness.core.collect import TrialRecord
from evalharness.core.harbor_job import deep_merge, validate_job_config

REPO_URL = "https://github.com/scaleapi/SWE-bench_Pro-os"
TASKS_SUBDIR = "v2/tasks"
HARD_IDS_FILE = "v2/hard51_ids.txt"
PREPARED_MARKER = "PREPARED"
REGRADE_FILE = "regrade.json"


@dataclass(frozen=True)
class Release:
    commit: str
    n_tasks: int
    hard_only: bool = False


RELEASES: dict[str, Release] = {
    "2.0.0": Release(commit="66f92766bba642462d4bbe5479e83f91f9211862", n_tasks=642),
    "2.0.0-hard": Release(
        commit="66f92766bba642462d4bbe5479e83f91f9211862", n_tasks=51, hard_only=True
    ),
}

_INSTANCE_RE = re.compile(r"^instance_(?P<repo>.+?)-[0-9a-f]{40}")

SOLVE_SH = f"""#!/bin/bash
# Re-grade: apply the agent's captured diff to a pristine image (same steps as upstream patch_replay).
set -uo pipefail
cd /app 2>/dev/null || cd /testbed 2>/dev/null || {{ echo "ERROR: Neither /app nor /testbed exists"; exit 1; }}
git apply --verbose /solution/{PATCH_FILE} \\
  || git apply --3way /solution/{PATCH_FILE} \\
  || patch --fuzz=3 -p1 -i /solution/{PATCH_FILE}
echo "apply exit code: $?"
git --no-pager diff --stat | tail -n 40
exit 0
"""


class PrepareError(RuntimeError):
    pass


def repo_of(task_name: str) -> str:
    """``instance_NodeBB__NodeBB-<sha>-vnan`` -> ``NodeBB/NodeBB``."""
    match = _INSTANCE_RE.match(task_name)
    return match["repo"].replace("__", "/", 1) if match else "unknown"


def fetch_tasks(dest: Path, commit: str, repo_url: str = REPO_URL) -> None:
    """Shallow, sparse checkout of the task folders at ``commit``."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)

    def git(*args: str) -> None:
        result = subprocess.run(
            ["git", *args], cwd=dest, capture_output=True, text=True, check=False
        )
        if result.returncode != 0:
            raise PrepareError(f"git {' '.join(args)} failed:\n{result.stderr.strip()}")

    git("init", "-q")
    git("remote", "add", "origin", repo_url)
    git("sparse-checkout", "set", "--no-cone", f"/{TASKS_SUBDIR}/", f"/{HARD_IDS_FILE}")
    git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", commit)
    git("checkout", "-q", "FETCH_HEAD")


class SweBenchProV2(Benchmark):
    name = "swebench-pro-v2"
    description = "SWE-bench Pro V2 (642 tasks; '2.0.0-hard' = HARD-51), re-graded in a fresh sandbox"
    default_version = "2.0.0"
    primary_metric = "reward"
    agent_network = "locked"
    agent_import_path = PATCH_CAPTURING_PI

    # --- prepare -----------------------------------------------------------------

    def prepare(self, ctx: PrepareContext) -> PreparedDataset:
        release = RELEASES.get(ctx.version)
        if release is None:
            raise PrepareError(
                f"Unknown {self.name} version {ctx.version!r}; known: {', '.join(RELEASES)}"
            )
        src = ctx.cache_dir / "src"
        marker = ctx.cache_dir / PREPARED_MARKER
        if (
            ctx.force
            or not marker.exists()
            or marker.read_text(encoding="utf-8").strip() != release.commit
            or not (src / TASKS_SUBDIR).is_dir()
        ):
            marker.unlink(missing_ok=True)
            fetch_tasks(src, release.commit)
            marker.write_text(release.commit, encoding="utf-8")

        tasks_dir = src / TASKS_SUBDIR
        all_tasks = sorted(
            p.name for p in tasks_dir.iterdir() if (p / "task.toml").is_file()
        )
        tasks = all_tasks
        if release.hard_only:
            hard = (src / HARD_IDS_FILE).read_text(encoding="utf-8").split()
            missing = sorted(set(hard) - set(all_tasks))
            if missing:
                raise PrepareError(f"HARD ids without a task folder: {missing[:5]}")
            tasks = sorted(hard)
        if len(tasks) != release.n_tasks:
            raise PrepareError(
                f"Expected {release.n_tasks} tasks at {release.commit[:10]}, found {len(tasks)}; "
                "re-run with force to fetch again"
            )
        return PreparedDataset(
            task_names=tasks, path=tasks_dir, groups={t: repo_of(t) for t in tasks}
        )

    def task_images(
        self, prepared: PreparedDataset, task_names: list[str]
    ) -> dict[str, str]:
        assert prepared.path is not None
        images = {}
        for task in task_names:
            config = tomllib.loads(
                (prepared.path / task / "task.toml").read_text(encoding="utf-8")
            )
            if image := config.get("environment", {}).get("docker_image"):
                images[task] = image
        return images

    # --- re-grade in a fresh sandbox ----------------------------------------------

    def postprocess(self, ctx: ChunkContext) -> None:
        if ctx.harbor is None:
            raise RuntimeError(
                f"{self.name} re-grading needs a Harbor runner in the ChunkContext"
            )
        assert ctx.prepared.path is not None
        regrade_root = ctx.run_dir / "regrade" / ctx.job_dir.name
        tasks_dir = regrade_root / "tasks"
        to_regrade: dict[str, Path] = {}

        for result_path in sorted(ctx.job_dir.glob("*/result.json")):
            trial_dir = result_path.parent
            data = json.loads(result_path.read_text(encoding="utf-8"))
            trial_name = data.get("trial_name", trial_dir.name)
            task = (data.get("task_name") or "").split("/")[-1]
            if not task:
                _write_regrade(trial_dir, reward=None, patch_bytes=0, note="result.json has no task_name")
                continue
            patch = trial_dir / "agent" / PATCH_FILE
            patch_bytes = patch.stat().st_size if patch.is_file() else 0
            if patch_bytes == 0:
                _write_regrade(trial_dir, reward=0.0, patch_bytes=0, note="no patch")
                continue
            build_regrade_task(
                ctx.prepared.path / task, patch, tasks_dir / trial_name, trial_name
            )
            to_regrade[trial_name] = trial_dir

        if not to_regrade:
            return
        config = self.regrade_job_config(
            ctx, regrade_root, tasks_dir, sorted(to_regrade)
        )
        validate_job_config(config)
        config_path = regrade_root / "config.yaml"
        config_path.write_text(
            yaml.safe_dump(config, sort_keys=False), encoding="utf-8"
        )
        ctx.harbor(config_path, ctx.env)

        regraded: dict[str, tuple[Path, dict[str, Any]]] = {}
        for result_path in sorted(
            (regrade_root / config["job_name"]).glob("*/result.json")
        ):
            data = json.loads(result_path.read_text(encoding="utf-8"))
            regraded[(data.get("task_name") or "").split("/")[-1]] = (result_path.parent, data)
        for trial_name, trial_dir in to_regrade.items():
            patch_bytes = (trial_dir / "agent" / PATCH_FILE).stat().st_size
            if trial_name not in regraded:
                _write_regrade(
                    trial_dir,
                    reward=None,
                    patch_bytes=patch_bytes,
                    note="re-grade produced no result",
                )
                continue
            regrade_dir, data = regraded[trial_name]
            rewards = (data.get("verifier_result") or {}).get("rewards") or {}
            exception = (data.get("exception_info") or {}).get("exception_type")
            _write_regrade(
                trial_dir,
                reward=float(rewards["reward"]) if "reward" in rewards else None,
                patch_bytes=patch_bytes,
                note=exception,
                regrade_trial_dir=str(regrade_dir),
            )

    def regrade_job_config(
        self,
        ctx: ChunkContext,
        regrade_root: Path,
        tasks_dir: Path,
        task_names: list[str],
    ) -> dict[str, Any]:
        config: dict[str, Any] = {
            "job_name": "job",
            "jobs_dir": str(regrade_root),
            "n_attempts": 1,
            "n_concurrent_trials": ctx.n_concurrent,
            "quiet": False,
            "environment": {"type": "docker", "delete": True},
            "agents": [{"name": "oracle"}],
            "datasets": [{"path": str(tasks_dir), "task_names": task_names}],
        }
        config = deep_merge(config, self.harbor_overrides())
        # Keep the run's environment/timeout settings, but not anything that replaces the agent or tasks.
        run = {
            k: v
            for k, v in ctx.harbor_overrides.items()
            if k not in {"agents", "datasets", "job_name", "jobs_dir", "n_attempts"}
        }
        return deep_merge(config, run)

    # --- metrics -------------------------------------------------------------------

    def metrics(self, record: TrialRecord) -> dict[str, float]:
        metrics: dict[str, float] = {"regraded": 0.0}
        if "reward" in record.rewards:
            metrics["reward_in_sandbox"] = record.rewards["reward"]
        path = Path(record.trial_dir) / REGRADE_FILE
        if path.is_file():
            regrade = json.loads(path.read_text(encoding="utf-8"))
            metrics["patch_bytes"] = float(regrade["patch_bytes"])
            if regrade.get("reward") is not None:
                metrics["reward"] = float(regrade["reward"])
                metrics["regraded"] = 1.0
        return metrics


def build_regrade_task(source: Path, patch: Path, dest: Path, trial_name: str) -> None:
    """Copy of the upstream task whose oracle solution applies the agent's patch."""
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(source, dest, ignore=shutil.ignore_patterns("solution"))
    (dest / "solution").mkdir()
    shutil.copyfile(patch, dest / "solution" / PATCH_FILE)
    solve = dest / "solution" / "solve.sh"
    solve.write_text(SOLVE_SH, encoding="utf-8", newline="\n")
    solve.chmod(0o755)
    # Harbor reports the task by its configured name; make it the agent trial name so results map back.
    toml_path = dest / "task.toml"
    new_name = f"swebench-pro-regrade/{trial_name}"
    lines = toml_path.read_text(encoding="utf-8").splitlines()
    table, replaced = None, False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("["):
            table = stripped.split("#")[0].strip()
        elif table == "[task]" and not replaced and re.match(r"name\s*=", stripped):
            lines[i] = f"name = {json.dumps(new_name)}"  # the whole line, so trailing comments can't leak
            replaced = True
    text = "\n".join(lines) + "\n"
    if not replaced or tomllib.loads(text).get("task", {}).get("name") != new_name:
        raise RuntimeError(f"Couldn't set the [task] name in {toml_path}")
    toml_path.write_text(text, encoding="utf-8", newline="\n")


def _write_regrade(
    trial_dir: Path,
    *,
    reward: float | None,
    patch_bytes: int,
    note: str | None,
    **extra: Any,
) -> None:
    payload = {"reward": reward, "patch_bytes": patch_bytes, "note": note, **extra}
    (trial_dir / REGRADE_FILE).write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )
