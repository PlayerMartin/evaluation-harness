"""Tests for the shared start checks every benchmark's healthcheck runs (specs/01-prepare.md, PREP-16)."""

from evalharness.benchmarks.deepswe import adapter as deepswe
from evalharness.benchmarks.shared import start_checks
from evalharness.benchmarks.swe_bench_live_multilang import adapter as swe_bench_live_multilang
from evalharness.benchmarks.swe_rebench_07_2026 import adapter as swe_rebench_07_2026

BASE = "0123456789abcdef0123456789abcdef01234567"


def test_history_checked_at_start() -> None:
    """PREP-16: every adapter's healthcheck runs the start checks against its base, before it records anything
    newer than the base."""
    assert start_checks(BASE) == f"test \"$(git -c safe.directory='*' rev-list --all --not {BASE} --count)\" = 0"
    healthchecks = [
        deepswe.healthcheck(BASE),
        swe_rebench_07_2026.healthcheck(BASE),
        swe_bench_live_multilang.healthcheck(BASE),
    ]
    for command in healthchecks:
        assert start_checks(BASE) in command
        if "refs/start" in command:
            assert command.index(start_checks(BASE)) < command.index("refs/start")
