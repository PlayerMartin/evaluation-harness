"""ACC-7 No-op fails: a run that changes no code gets reward 0.0."""

# Fails: the run that changes no code gets 1.0, so the graded tests pass without any fix.

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason

PASSES = "No-op passes (ACC-7)"  # ACC-3: the reason excluded.json gets


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    if any(t.passed for t in evidence.trials_of("nop")):
        return [Reason("drop", PASSES)]
    return []
