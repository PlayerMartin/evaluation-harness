"""Tests for the ACC-9 gate (verifier headroom)."""

from gate_helpers import evidence, make_task, texts, trial

from evalharness.acceptance.entity import Trial
from evalharness.acceptance.gates import headroom


def flags(*trials: Trial) -> list[str]:
    return texts(headroom.reasons(make_task(verifier_timeout_sec=3000.0), evidence(*trials)))


def test_headroom_edge_cases() -> None:
    """Gate edge cases (ACC-9): exactly half passes, a second more is flagged; no time counts as 0; only 4 passes."""
    assert flags(*(trial(f"gold-{n}", seconds=s) for n, s in enumerate((1500, 10, None, 20), start=1))) == []
    slow = (trial("gold-1", seconds=1501), *(trial(f"gold-{n}", seconds=10) for n in (2, 3, 4)))
    assert flags(*slow) == ["Slow verifier (ACC-9): 1501 s of 3000 s"]
    assert flags(*slow[:3]) == []  # the fourth gold run never ran
    assert flags(*slow[:3], trial("gold-4", 0.0, seconds=2900)) == []  # gold fails: ACC-6's
