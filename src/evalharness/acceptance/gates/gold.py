"""ACC-6 Gold passes: in every online run, and in the run with the verifier offline."""

# Fails: online gold rewards 1.0, 1.0, 0.0, 1.0 (drop: flaky); or 1.0 online but 0.0 with the verifier offline
# (review: the tests need the network).

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason

FAILS = "Gold fails (ACC-6)"  # ACC-3: the reason excluded.json gets


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    found = []
    # Flaky (1.0 in some runs only) or broken: the gold patch is the only proof the task can be solved.
    if any(t.failed for t in evidence.trials_of("gold")):
        found.append(Reason("drop", FAILS))
    # The tests need the network, while the agent works offline, so it can't run them to check its work.
    if any(t.failed for t in evidence.trials_of("offline")):
        found.append(Reason("review", "Gold needs network (ACC-6)"))
    return found
