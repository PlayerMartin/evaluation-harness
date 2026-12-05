"""`evalharness prepare <benchmark>`: upstream benchmark -> datasets/<benchmark>/."""

import shutil
import tempfile
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.dataset import check_split, read_split, split_path, tasks_dir, write_index, write_split
from evalharness.split import DEV_FRACTION, SEED, Split, make_split
from evalharness.swe_bench_pro_v2 import adapter


def prepare(
    benchmark: str,
    datasets_root: Path,
    source_url: str = adapter.REPO_URL,
    source_commit: str = adapter.COMMIT,
) -> str:
    """Build the dataset and return a one-line summary. The source is a parameter so tests need no network."""
    if benchmark != adapter.NAME:
        raise EvalHarnessError(f"Unknown benchmark {benchmark!r}; known: {adapter.NAME}")
    dataset_dir = datasets_root / benchmark
    datasets_root.mkdir(parents=True, exist_ok=True)
    # PREP-10: everything is built and checked in a staging dir next to the dataset, then moved into place.
    staging = Path(tempfile.mkdtemp(prefix=f".{benchmark}-", dir=datasets_root))
    try:
        # In the system temp dir: inside the project, background git runs added files to it during cleanup.
        with tempfile.TemporaryDirectory(prefix="evalharness-upstream-") as upstream_dir:
            upstream_tasks = adapter.fetch(Path(upstream_dir) / "repo", source_url, source_commit)
            tasks = adapter.build(upstream_tasks, staging / "tasks")
        if len(tasks) != adapter.EXPECTED_TASKS:  # PREP-5
            raise EvalHarnessError(
                f"{benchmark}: expected {adapter.EXPECTED_TASKS} tasks, the adapter kept {len(tasks)}"
            )
        new_split: Split | None = None
        if split_path(dataset_dir).is_file():  # SPLIT-6: an existing split is only checked, never rewritten
            split = read_split(dataset_dir)
            check_split(split, [t.id for t in tasks], dataset_dir)  # SPLIT-7
        else:
            split = new_split = make_split(tasks, DEV_FRACTION, SEED)

        dataset_dir.mkdir(exist_ok=True)
        if tasks_dir(dataset_dir).exists():
            tasks_dir(dataset_dir).rename(staging / "old-tasks")
        (staging / "tasks").rename(tasks_dir(dataset_dir))
        write_index(dataset_dir, tasks)
        if new_split is not None:  # PREP-11
            write_split(dataset_dir, new_split)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return f"prepared {benchmark}: {len(tasks)} tasks ({len(split.dev)} dev, {len(split.eval)} eval) in {dataset_dir}"
