"""SWE-bench Pro V2: upstream Harbor tasks at a pinned commit, graded in a fresh container from the agent's diff."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import tomlkit

from evalharness.benchmark import Benchmark
from evalharness.tasks import TaskError, captured_patch, git_checkout, patch_collect_command

REPO_URL = "https://github.com/scaleapi/SWE-bench_Pro-os"
COMMIT = "66f92766bba642462d4bbe5479e83f91f9211862"
TASKS_SUBDIR = "v2/tasks"
HARD_IDS_FILE = "v2/hard51_ids.txt"
UPSTREAM_TEST = "upstream_test.sh"

_INSTANCE_RE = re.compile(r"^instance_(?P<repo>.+?)-[0-9a-f]{40}")

# The verifier runs in a fresh container from the task image: apply the agent's diff the way upstream's
# patch_replay does, then run the unchanged upstream verifier. A diff that doesn't apply scores 0.
TEST_SH = f"""#!/bin/bash
mkdir -p /logs/verifier
cd /app 2>/dev/null || cd /testbed 2>/dev/null \\
  || {{ echo "ERROR: Neither /app nor /testbed exists"; echo 0 > /logs/verifier/reward.txt; exit 1; }}
P=/logs/artifacts/model.patch
echo "patch bytes: $(wc -c < "$P" 2>/dev/null || echo missing)"
if [ -s "$P" ]; then
  git apply --verbose "$P" || git apply --3way "$P" || patch --fuzz=3 -p1 -i "$P" \\
    || {{ echo "patch failed to apply"; echo 0 > /logs/verifier/reward.txt; exit 0; }}
fi
exec bash /tests/{UPSTREAM_TEST}
"""


def repo_of(task_name: str) -> str:
    """``instance_NodeBB__NodeBB-<sha>-vnan`` -> ``NodeBB/NodeBB``."""
    match = _INSTANCE_RE.match(task_name)
    return match["repo"].replace("__", "/", 1) if match else "unknown"


def materialize(work_dir: Path, tasks_dir: Path) -> None:
    src = work_dir / "src"
    git_checkout(REPO_URL, COMMIT, src, sparse=[f"/{TASKS_SUBDIR}/", f"/{HARD_IDS_FILE}"])
    for task in sorted((src / TASKS_SUBDIR).iterdir()):
        if (task / "task.toml").is_file():
            dest = tasks_dir / task.name
            shutil.copytree(task, dest)
            fresh_container_grading(dest)


def fresh_container_grading(task_dir: Path) -> None:
    """Capture the agent's diff after the agent phase; grade it in a separate verifier container."""
    toml_path = task_dir / "task.toml"
    doc = tomlkit.parse(toml_path.read_text(encoding="utf-8"))
    verifier = doc.get("verifier")
    if verifier is None or verifier.get("collect") not in (None, []) or "environment_mode" in verifier:
        raise TaskError(f"{toml_path}: unexpected [verifier] table, the transform needs updating")
    verifier["environment_mode"] = "separate"
    hooks = tomlkit.aot()
    hooks.append(tomlkit.table() | {"command": patch_collect_command("/app /testbed"), "timeout_sec": 300.0})
    verifier["collect"] = hooks
    toml_path.write_text(tomlkit.dumps(doc), encoding="utf-8")

    tests = task_dir / "tests"
    (tests / "test.sh").rename(tests / UPSTREAM_TEST)
    (tests / "test.sh").write_text(TEST_SH, encoding="utf-8", newline="\n")
    (tests / "test.sh").chmod(0o755)


def tags(name, config, work_dir) -> list[str]:
    hard = (work_dir / "src" / HARD_IDS_FILE).read_text(encoding="utf-8").split()
    return ["hard51"] if name in hard else []


def score(trial: dict, grade: dict | None) -> dict[str, float]:
    patch = captured_patch(Path(trial["trial_dir"]))
    metrics = {"patch_bytes": float(patch.stat().st_size) if patch.is_file() else 0.0}
    if "reward" in trial["rewards"]:
        metrics["reward"] = trial["rewards"]["reward"]
    return metrics


BENCHMARK = Benchmark(
    name="swebench-pro-v2",
    description="SWE-bench Pro V2 (642 tasks; filter 'hard51': HARD-51), graded in a fresh container",
    pin=COMMIT[:12],
    expected_tasks=642,
    expected_tags={"hard51": 51},
    materialize=materialize,
    tags=tags,
    group=lambda name, config: repo_of(name),
    score=score,
)
