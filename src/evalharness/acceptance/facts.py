"""Each task's facts from its benchmark's own acceptance module (ACC-26)."""

from pathlib import Path

from unidiff.errors import UnidiffParseError

from evalharness import EvalHarnessError
from evalharness.acceptance.entity import AcceptanceTask
from evalharness.benchmarks.deepswe import acceptance as deepswe
from evalharness.benchmarks.deepswe.adapter import NAME as DEEPSWE
from evalharness.benchmarks.dev_sanity.adapter import NAME as DEV_SANITY
from evalharness.benchmarks.swe_bench_live_multilang import acceptance as swe_bench_live_multilang
from evalharness.benchmarks.swe_bench_live_multilang.adapter import NAME as SWE_BENCH_LIVE_MULTILANG
from evalharness.benchmarks.swe_rebench_07_2026 import acceptance as swe_rebench_07_2026
from evalharness.benchmarks.swe_rebench_07_2026.adapter import NAME as SWE_REBENCH_07_2026

BENCHMARKS = (DEEPSWE, SWE_BENCH_LIVE_MULTILANG, SWE_REBENCH_07_2026)


def task_benchmark(dataset: str, stratum: str) -> str:
    """ACC-26: a dev-sanity task is its source dataset's."""
    benchmark = stratum if dataset == DEV_SANITY else dataset
    if benchmark not in BENCHMARKS:
        raise EvalHarnessError(f"accept: unknown benchmark {benchmark!r}; known: {', '.join(BENCHMARKS)}")
    return benchmark


def read_task(benchmark: str, task_dir: Path) -> AcceptanceTask:
    """DSW-10, SBL-11, SRB-10; any missing file or field fails, naming the task."""
    try:
        if benchmark == DEEPSWE:
            return deepswe.read_task(task_dir)
        if benchmark == SWE_BENCH_LIVE_MULTILANG:
            return swe_bench_live_multilang.read_task(task_dir)
        return swe_rebench_07_2026.read_task(task_dir)
    except (OSError, ValueError, KeyError, TypeError, IndexError, UnidiffParseError) as exc:
        raise EvalHarnessError(f"task {task_dir.name} ({task_dir}): unreadable for acceptance ({exc!r})") from exc


def graded_results(task: AcceptanceTask, verifier_dir: Path) -> dict[str, bool] | None:
    """ACC-18: per graded test (`f2p:<id>`, `p2p:<id>`) whether it passed, as the benchmark's grader judges it."""
    if task.benchmark == DEEPSWE:
        return deepswe.graded_results(task, verifier_dir)
    if task.benchmark == SWE_BENCH_LIVE_MULTILANG:
        return swe_bench_live_multilang.graded_results(task, verifier_dir)
    return swe_rebench_07_2026.graded_results(task, verifier_dir)
