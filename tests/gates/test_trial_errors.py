"""Tests for the ACC-30 gate (trial errors)."""

from gate_helpers import GOLD, evidence, make_task, texts, trial

from evalharness.acceptance.gates import trial_errors
from evalharness.acceptance.verdict import ends_runs


def test_trial_errors_edge_cases() -> None:
    """Gate edge cases (ACC-28, 30): an error in a late trial is undecided and ends the runs; a healthcheck isn't."""
    task = make_task()
    late = (*GOLD, trial("nop-1", None, outcome="infrastructure", error="RuntimeError"))
    assert texts(trial_errors.reasons(task, evidence(*late))) == ["Infrastructure (ACC-30): nop-1: RuntimeError"]
    assert ends_runs(task, late)
    timeout = trial("gold-3", None, outcome="verifier timeout", error="VerifierTimeoutError")
    assert texts(trial_errors.reasons(task, evidence(*GOLD[:2], timeout))) == [
        "Verifier timeout (ACC-30): gold-3: VerifierTimeoutError"
    ]
    healthcheck = trial("gold-1", None, outcome="healthcheck", error="HealthcheckError")
    assert texts(trial_errors.reasons(task, evidence(healthcheck))) == []  # ACC-5's
