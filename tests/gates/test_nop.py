"""Tests for the ACC-7 gate (no-op fails)."""

from gate_helpers import GOLD, evidence, make_task, texts, trial

from evalharness.acceptance.gates import nop
from evalharness.acceptance.verdict import ends_runs


def test_nop_edge_cases() -> None:
    """Gate edge cases (ACC-7, 28): 1.0 is a drop that ends the runs; a partial reward or no reward isn't."""
    task = make_task()
    passes = (*GOLD, trial("nop-1", 1.0))
    assert texts(nop.reasons(task, evidence(*passes))) == ["No-op passes (ACC-7)"]
    assert ends_runs(task, passes)
    partial = (*GOLD, trial("nop-1", 0.5))
    assert texts(nop.reasons(task, evidence(*partial))) == []
    assert not ends_runs(task, partial)
    infrastructure = trial("nop-1", None, outcome="infrastructure", error="RuntimeError")
    assert texts(nop.reasons(task, evidence(*GOLD, infrastructure))) == []
