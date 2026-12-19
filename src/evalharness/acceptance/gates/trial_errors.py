"""ACC-30 Trial errors: a trial with no reward after its tries, but a failed healthcheck (ACC-5), is undecided."""

# Fails (undecided): every try of gold-2 ends in a Docker error before a reward; or a run's verifier times out.

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    found = []
    for trial in evidence.trials:
        if trial.outcome in ("verifier timeout", "infrastructure"):
            found.append(Reason("undecided", f"{trial.outcome.capitalize()} (ACC-30): {trial.name}: {trial.error}"))
    return found
