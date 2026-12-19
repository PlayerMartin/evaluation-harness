"""ACC-5 Image: it can be pulled, it passes the healthcheck, and the no-op run's probe finds the base on glibc."""

# Fails: `docker pull` of the image fails 3 times (drop); or the probe's HEAD is a commit other than the base;
# or the image is Alpine (musl), not glibc.

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason

UNAVAILABLE = "Image unavailable (ACC-5)"  # ACC-3: the reason excluded.json gets


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    found = []
    if evidence.pull_error is not None:
        found.append(Reason("drop", UNAVAILABLE))
    for trial in evidence.trials:
        if trial.outcome == "healthcheck":  # ACC-30: in every try
            found.append(Reason("review", f"Bad image (ACC-5): healthcheck failed in every try of {trial.name}"))
    probe = evidence.probe
    if probe is None:
        return found
    if not probe.is_at(task.base_commit):
        found.append(
            Reason("review", f"Bad image (ACC-5): HEAD {probe.head or 'missing'} is not the base {task.base_commit}")
        )
    if not probe.is_glibc:
        found.append(Reason("review", f"Bad image (ACC-5): not glibc ({probe.glibc or 'no output'})"))
    return found
