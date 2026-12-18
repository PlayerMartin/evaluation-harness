"""`evalharness prepare <benchmark>`: upstream benchmark -> datasets/<benchmark>/."""

import shutil
import tempfile
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.benchmarks.deepswe import adapter as deepswe
from evalharness.benchmarks.dev_sanity import adapter as dev_sanity
from evalharness.benchmarks.swe_bench_live_multilang import adapter as swe_bench_live_multilang
from evalharness.benchmarks.swe_bench_pro_v2 import adapter as swe_bench_pro_v2
from evalharness.benchmarks.swe_bench_promax import adapter as swe_bench_promax
from evalharness.benchmarks.swe_gen_js import adapter as swe_gen_js
from evalharness.benchmarks.swe_rebench_07_2026 import adapter as swe_rebench_07_2026
from evalharness.dataset import check_split, read_split, split_path, tasks_dir, write_index, write_split
from evalharness.split import DEV_FRACTION, SEED, Split, make_split


def prepare(
    benchmark: str,
    datasets_root: Path,
    harbor: list[str],
    source_url: str = swe_bench_pro_v2.REPO_URL,
    source_commit: str = swe_bench_pro_v2.COMMIT,
    live_base_url: str = swe_bench_live_multilang.BASE_URL,
    gen_js_url: str = swe_gen_js.REPO_URL,
    gen_js_commit: str = swe_gen_js.COMMIT,
    promax_base_url: str = swe_bench_promax.BASE_URL,
) -> str:
    """Build the dataset and return a one-line summary. The sources are parameters so tests need no network."""
    known = (
        swe_bench_pro_v2.NAME,
        deepswe.NAME,
        swe_bench_live_multilang.NAME,
        swe_rebench_07_2026.NAME,
        swe_gen_js.NAME,
        swe_bench_promax.NAME,
        dev_sanity.NAME,
    )
    if benchmark not in known:  # PREP-1
        raise EvalHarnessError(f"Unknown benchmark {benchmark!r}; known: {', '.join(known)}")
    dataset_dir = datasets_root / benchmark
    datasets_root.mkdir(parents=True, exist_ok=True)
    # PREP-10: everything is built and checked in a staging dir next to the dataset, then moved into place.
    staging = Path(tempfile.mkdtemp(prefix=f".{benchmark}-", dir=datasets_root))
    try:
        # In the system temp dir: inside the project, background git runs added files to it during cleanup.
        with tempfile.TemporaryDirectory(prefix="evalharness-upstream-") as upstream_dir:
            if benchmark == swe_bench_pro_v2.NAME:
                upstream_tasks = swe_bench_pro_v2.fetch(Path(upstream_dir) / "repo", source_url, source_commit)
                tasks = swe_bench_pro_v2.build(upstream_tasks, staging / "tasks")
                expected_tasks, dev_fraction = swe_bench_pro_v2.EXPECTED_TASKS, DEV_FRACTION
            elif benchmark == swe_bench_live_multilang.NAME:
                files = swe_bench_live_multilang.fetch(Path(upstream_dir), live_base_url)
                tasks = swe_bench_live_multilang.build(files, staging / "tasks")
                expected_tasks, dev_fraction = swe_bench_live_multilang.EXPECTED_TASKS, DEV_FRACTION  # SBL-9
            elif benchmark == swe_rebench_07_2026.NAME:
                upstream_tasks = swe_rebench_07_2026.fetch(Path(upstream_dir), harbor)
                tasks = swe_rebench_07_2026.build(upstream_tasks, staging / "tasks")
                expected_tasks, dev_fraction = swe_rebench_07_2026.EXPECTED_TASKS, DEV_FRACTION  # SRB-9
            elif benchmark == swe_gen_js.NAME:
                upstream_tasks = swe_gen_js.fetch(Path(upstream_dir) / "repo", gen_js_url, gen_js_commit)
                tasks = swe_gen_js.build(upstream_tasks, staging / "tasks")
                expected_tasks, dev_fraction = swe_gen_js.EXPECTED_TASKS, DEV_FRACTION  # SGJ-9
            elif benchmark == dev_sanity.NAME:
                tasks = dev_sanity.build(datasets_root, staging / "tasks")
                expected_tasks, dev_fraction = dev_sanity.EXPECTED_TASKS, dev_sanity.DEV_FRACTION  # DSN-6
            elif benchmark == swe_bench_promax.NAME:
                files = swe_bench_promax.fetch(Path(upstream_dir), promax_base_url)
                tasks = swe_bench_promax.build(files, staging / "tasks")
                expected_tasks, dev_fraction = swe_bench_promax.EXPECTED_TASKS, DEV_FRACTION  # PMX-10
            else:
                upstream_tasks = deepswe.fetch(Path(upstream_dir), harbor)
                tasks = deepswe.build(upstream_tasks, staging / "tasks")
                expected_tasks, dev_fraction = deepswe.EXPECTED_TASKS, deepswe.DEV_FRACTION  # SPLIT-9
        if len(tasks) != expected_tasks:  # PREP-5
            raise EvalHarnessError(f"{benchmark}: expected {expected_tasks} tasks, the adapter kept {len(tasks)}")
        new_split: Split | None = None
        if split_path(dataset_dir).is_file():  # SPLIT-6: an existing split is only checked, never rewritten
            split = read_split(dataset_dir)
            check_split(split, [t.id for t in tasks], dataset_dir)  # SPLIT-7
        else:
            split = new_split = make_split(tasks, dev_fraction, SEED)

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
