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
EXPECTED_TASKS = 18  # DSN-3
DEV_FRACTION = 1.0  # DSN-6, SPLIT-9: every task in dev
# DSN-2
TASKS = {
    deepswe.NAME: (
        "katex-multicolumn-array-spans",
        "koota-deferred-mutation-buffer",
        "kysely-window-grouping-helpers",
        "testem-bail-on-test-failure",
    ),
    swe_rebench_07_2026.NAME: (
        "danny-avila__LibreChat-13166",
        "facebook__lexical-8676",
        "promptfoo__promptfoo-9313",
    ),
    swe_bench_live_multilang.NAME: (
        "Automattic__mongoose-15534",
        "TanStack__form-1664",
        "aralroca__next-translate-1259",
        "grommet__grommet-7709",
        "katspaugh__wavesurfer.js-4166",
        "monkeytypegame__monkeytype-6830",
        "nodejs__undici-5000",
        "playcanvas__engine-9002",
        "preactjs__preact-3855",
        "vueuse__vueuse-5336",
        "webdriverio__webdriverio-14672",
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
