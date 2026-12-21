"""Tests for the ACC-7 gate (no-op fails)."""

from gate_helpers import GOLD, NOP, evidence, make_task, texts, trial

from evalharness.acceptance.gates import nop


def test_nop_edge_cases() -> None:
    """Gate edge cases (ACC-7): 1.0 in any no-op run is a drop; a partial reward or no reward isn't."""
    task = make_task()
    flaky = (*GOLD, NOP, NOP, trial("nop-3", 1.0))
    assert texts(nop.reasons(task, evidence(*flaky))) == ["No-op passes (ACC-7)"]
    partial = (*GOLD, trial("nop-1", 0.5))
    assert texts(nop.reasons(task, evidence(*partial))) == []
    infrastructure = trial("nop-1", None, outcome="infrastructure", error="RuntimeError")
    assert texts(nop.reasons(task, evidence(*GOLD, infrastructure))) == []
