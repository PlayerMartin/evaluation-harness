from evalharness import EvalHarnessError
from evalharness.benchmark import Benchmark
from evalharness.benchmarks import swe_opt, swebench_pro_v2, terminal_bench

BENCHMARKS: dict[str, Benchmark] = {
    b.name: b for b in [swebench_pro_v2.BENCHMARK, swe_opt.BENCHMARK, terminal_bench.BENCHMARK]
}


class UnknownBenchmarkError(EvalHarnessError):
    pass


def get_benchmark(name: str, benchmarks: dict[str, Benchmark] = BENCHMARKS) -> Benchmark:
    if name not in benchmarks:
        raise UnknownBenchmarkError(f"Unknown benchmark {name!r}. Known: {', '.join(sorted(benchmarks))}")
    return benchmarks[name]
