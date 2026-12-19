"""ACC-4 Valid task files: `harbor lint` with its default rules reports nothing."""

# Fails: the environment's Dockerfile copies `tests/` into the agent image, so `harbor lint` reports
# `agent-image-test-leak`.

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    return [Reason("review", f"Invalid task files (ACC-4): {finding}") for finding in evidence.lint_findings]
