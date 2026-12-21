"""ACC-7 No-op fails: no run that changes no code gets reward 1.0."""

# Fails: the third of the runs that change no code gets 1.0: the graded tests can pass without any fix, so a wrong
# fix can pass by chance too.

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    if any(t.passed for t in evidence.trials_of("nop")):
        return [Reason("drop", "No-op passes (ACC-7)")]
    return []
