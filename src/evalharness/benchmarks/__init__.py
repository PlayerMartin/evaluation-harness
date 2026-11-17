from evalharness import EvalHarnessError
from evalharness.benchmark import Benchmark
from evalharness.benchmarks.swe_opt import SweOpt
from evalharness.benchmarks.swebench_pro_v2 import SweBenchProV2
from evalharness.benchmarks.terminal_bench import TerminalBench

BENCHMARKS: dict[str, type[Benchmark]] = {b.name: b for b in [SweBenchProV2, SweOpt, TerminalBench]}


class UnknownBenchmarkError(EvalHarnessError):
    pass


def get_benchmark(name: str, benchmarks: dict[str, type[Benchmark]] = BENCHMARKS) -> Benchmark:
    if name not in benchmarks:
        raise UnknownBenchmarkError(f"Unknown benchmark {name!r}. Known: {', '.join(sorted(benchmarks))}")
    return benchmarks[name]()
