"""Tests for the ACC-6 gate (gold passes)."""

from gate_helpers import GOLD, NOP, evidence, make_task, texts, trial

from evalharness.acceptance.gates import gold
from evalharness.acceptance.verdict import ends_runs


def test_gold_edge_cases() -> None:
    """Gate edge cases (ACC-6, 28): a partial reward is a failure that ends the runs; offline 0.5 is a review."""
    task = make_task()
    half = (trial("gold-1", 0.5),)
    assert texts(gold.reasons(task, evidence(*half))) == ["Gold fails (ACC-6)"]
    assert ends_runs(task, half)
    offline = trial("offline-1", 0.5)
    assert texts(gold.reasons(task, evidence(*GOLD, NOP, offline))) == ["Gold needs network (ACC-6)"]
    assert texts(gold.reasons(task, evidence(*GOLD, NOP, trial("offline-1")))) == []
