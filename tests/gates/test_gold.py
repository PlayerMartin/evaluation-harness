"""Tests for the ACC-6 gate (gold passes)."""

from gate_helpers import GOLD, NOP, evidence, make_task, texts, trial

from evalharness.acceptance.gates import gold


def test_gold_edge_cases() -> None:
    """Gate edge cases (ACC-6): a partial reward is a failure; 4 passes are none."""
    task = make_task()
    half = (trial("gold-1", 0.5),)
    assert texts(gold.reasons(task, evidence(*half))) == ["Gold fails (ACC-6)"]
    assert texts(gold.reasons(task, evidence(*GOLD, NOP))) == []
