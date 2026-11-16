import pytest

from evalharness.benchmarks import BENCHMARKS, UnknownBenchmarkError, get_benchmark


def test_unknown_benchmark(benchmarks):
    with pytest.raises(UnknownBenchmarkError, match="Known: fake, fake-locked"):
        get_benchmark("nope", benchmarks)


def test_builtin_benchmarks():
    assert "swebench-pro-v2" in BENCHMARKS
