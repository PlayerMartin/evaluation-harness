"""ACC-5 Image: it can be pulled, it passes the healthcheck, and the first no-op run finds the base commit."""

# Fails: `docker pull` of the image fails 3 times; or every try of a trial fails the healthcheck (a commit newer
# than the base is reachable); or the HEAD the first no-op run printed is a commit other than the base.

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    found = []
    if evidence.pull_error is not None:
        found.append(Reason("drop", "Image unavailable (ACC-5)"))
    for trial in evidence.trials:
        if trial.outcome == "healthcheck":  # ACC-30: in every try
            found.append(Reason("drop", f"Bad image (ACC-5): healthcheck failed in every try of {trial.name}"))
    if evidence.head is not None and not task.is_at(evidence.head):
        found.append(
            Reason("drop", f"Bad image (ACC-5): HEAD {evidence.head or 'missing'} is not the base {task.base_commit}")
        )
    return found
