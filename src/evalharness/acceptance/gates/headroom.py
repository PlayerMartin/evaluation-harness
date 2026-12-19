"""ACC-9 Verifier headroom: the slowest online gold run's verifier takes at most half the verifier timeout."""

# Fails: the verifier timeout is 600 s and the slowest online gold run's verifier took 380 s.

from evalharness.acceptance.entity import GOLD_RUNS, AcceptanceTask, Evidence, Reason


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    gold = evidence.trials_of("gold")
    if len(gold) < GOLD_RUNS or not all(t.passed for t in gold):
        return []
    slowest = max(t.verifier_seconds or 0.0 for t in gold)
    if slowest <= task.verifier_timeout_sec / 2:
        return []
    return [Reason("review", f"Slow verifier (ACC-9): {slowest:.0f} s of {task.verifier_timeout_sec:.0f} s")]
