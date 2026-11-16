from evalharness import EvalHarnessError
from evalharness.benchmark import Benchmark
from evalharness.benchmarks.swebench_pro_v2 import SweBenchProV2

BENCHMARKS: dict[str, type[Benchmark]] = {b.name: b for b in [SweBenchProV2]}


class UnknownBenchmarkError(EvalHarnessError):
    pass


def get_benchmark(name: str, benchmarks: dict[str, type[Benchmark]] = BENCHMARKS) -> Benchmark:
    if name not in benchmarks:
        raise UnknownBenchmarkError(f"Unknown benchmark {name!r}. Known: {', '.join(sorted(benchmarks))}")
    return benchmarks[name]()
