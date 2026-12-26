"""Adapter for dev-sanity, a fixed dev subset of prepared datasets (specs/benchmarks/dev-sanity.md)."""

import shutil
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.benchmarks.deepswe import adapter as deepswe
from evalharness.benchmarks.swe_bench_live_multilang import adapter as swe_bench_live_multilang
from evalharness.benchmarks.swe_rebench_07_2026 import adapter as swe_rebench_07_2026
from evalharness.dataset import read_index, read_split, tasks_dir
from evalharness.split import Task

NAME = "dev-sanity"  # DSN-1
EXPECTED_TASKS = 17  # DSN-3
DEV_FRACTION = 1.0  # DSN-6, SPLIT-9: every task in dev
# DSN-2
TASKS = {
    deepswe.NAME: (
        "arktype-json-schema-refs-dependencies",
        "clack-async-autocomplete-options",
        "katex-multicolumn-array-spans",
        "obsidian-linter-link-format-conversion",
        "testem-bail-on-test-failure",
        "ts-pattern-match-each",
    ),
    swe_rebench_07_2026.NAME: (
        "danny-avila__LibreChat-13166",
        "ueberdosis__tiptap-7896",
        "vuejs__core-14877",
    ),
    swe_bench_live_multilang.NAME: (
        "Automattic__mongoose-15534",
        "jhlywa__chess.js-546",
        "katspaugh__wavesurfer.js-4166",
        "less__less.js-4349",
        "openai__openai-agents-js-205",
        "sveltejs__svelte-16526",
        "sveltejs__svelte-16649",
        "withastro__starlight-3293",
    ),
}


def build(datasets_root: Path, out: Path) -> list[Task]:
    """Copy the listed tasks from their source datasets into ``out``; any listed task not in dev fails (DSN-4)."""
    out.mkdir(parents=True)
    tasks = []
    for source, task_ids in TASKS.items():
        source_dir = datasets_root / source
        index_ids = set(read_index(source_dir))  # DSN-4: fails naming the source to prepare first
        dev = set(read_split(source_dir).dev)
        for task_id in task_ids:
            if task_id not in index_ids:
                raise EvalHarnessError(f"{NAME}: task {task_id} is not in {source}'s index")
            if task_id not in dev:
                raise EvalHarnessError(f"{NAME}: task {task_id} is not in {source}'s dev split")
            task_dir = tasks_dir(source_dir) / task_id
            if not task_dir.is_dir():
                raise EvalHarnessError(f"{NAME}: task dir {task_dir} missing; run `evalharness prepare {source}`")
            shutil.copytree(task_dir, out / task_id)  # DSN-5: byte for byte
            tasks.append(Task(id=task_id, stratum=source))  # DSN-6
    return tasks
