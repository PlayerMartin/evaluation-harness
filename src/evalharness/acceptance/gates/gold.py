"""ACC-6 Gold passes: in every online run."""

# Fails: online gold rewards 1.0, 1.0, 0.0: flaky, so the reward of a correct fix is chance.

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    # Flaky (1.0 in some runs only) or broken: the gold patch is the only proof the task can be solved.
    if any(t.failed for t in evidence.trials_of("gold")):
        return [Reason("drop", "Gold fails (ACC-6)")]
    return []
