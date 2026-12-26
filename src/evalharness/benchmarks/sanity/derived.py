"""Datasets copied from prepared datasets: dev-sanity and goal-evaluator-sanity (DSN-4 to DSN-6, GES-4)."""

import shutil
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.dataset import read_index, read_split, tasks_dir
from evalharness.split import Task

DEV_FRACTION = 1.0  # DSN-6, SPLIT-9: every task in dev


def copy_tasks(name: str, task_ids_by_source: dict[str, tuple[str, ...]], datasets_root: Path, out: Path) -> list[Task]:
    """Copy the listed tasks from their source datasets into ``out``; any listed task not in dev fails (DSN-4)."""
    out.mkdir(parents=True)
    tasks = []
    for source, task_ids in task_ids_by_source.items():
        source_dir = datasets_root / source
        index_ids = set(read_index(source_dir))  # DSN-4: fails naming the source to prepare first
        dev = set(read_split(source_dir).dev)
        for task_id in task_ids:
            if task_id not in index_ids:
                raise EvalHarnessError(f"{name}: task {task_id} is not in {source}'s index")
            if task_id not in dev:
                raise EvalHarnessError(f"{name}: task {task_id} is not in {source}'s dev split")
            task_dir = tasks_dir(source_dir) / task_id
            if not task_dir.is_dir():
                raise EvalHarnessError(f"{name}: task dir {task_dir} missing; run `evalharness prepare {source}`")
            shutil.copytree(task_dir, out / task_id)  # DSN-5: byte for byte
            tasks.append(Task(id=task_id, stratum=source))  # DSN-6
    return tasks
