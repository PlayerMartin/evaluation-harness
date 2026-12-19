"""ACC-24 Shipped changes: the no-op run's probe finds no tracked file changed but lockfiles."""

# Fails: the image ships `src/a.js` already edited, so `git status` lists ` M src/a.js` before the agent starts.
# A changed `package-lock.json` alone passes.

from evalharness.acceptance.entity import LOCKFILES, AcceptanceTask, Evidence, Reason


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    if evidence.probe is None:
        return []
    # `git status --porcelain` puts a 2-letter code and a space before the path. Package managers rewrite lockfiles
    # on most installs, so a changed lockfile says nothing about the task.
    shipped = [line.strip() for line in evidence.probe.status if line[3:].split("/")[-1] not in LOCKFILES]
    if not shipped:
        return []
    return [Reason("review", f"Shipped changes (ACC-24): {', '.join(shipped)}")]
