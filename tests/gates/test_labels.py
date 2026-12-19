"""Tests for the ACC-18 gate (test results agree with the labels)."""

from gate_helpers import F2P, GOLD, NOP, P2P, evidence, make_probe, make_task, texts, trial

from evalharness.acceptance.gates import labels


def test_labels_edge_cases() -> None:
    """Gate edge cases (ACC-18): both labels wrong; no per-test results; a no-op without 0.0 isn't judged here."""
    task = make_task()
    wrong = {f"f2p:{F2P[0]}": True, f"p2p:{P2P[0]}": False}
    assert texts(labels.reasons(task, evidence(*GOLD, NOP, probe=make_probe(), nop_results=wrong))) == [
        f"Wrong labels (ACC-18): F2P passes without the fix: {F2P[0]}",
        f"Wrong labels (ACC-18): P2P fails without the fix: {P2P[0]}",
    ]
    assert texts(labels.reasons(task, evidence(*GOLD, NOP, probe=make_probe()))) == [
        "Wrong labels (ACC-18): no per-test results in the no-op run"
    ]
    assert texts(labels.reasons(task, evidence(*GOLD, trial("nop-1", 1.0)))) == []
    infrastructure = trial("nop-1", None, outcome="infrastructure", error="RuntimeError")
    assert texts(labels.reasons(task, evidence(*GOLD, infrastructure))) == []
