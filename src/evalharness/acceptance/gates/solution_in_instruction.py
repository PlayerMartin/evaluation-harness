"""ACC-12 Solution in the instruction: at least half the gold patch's long added lines appear in it verbatim."""

# Fails: the instruction pastes the fix: 4 of the gold patch's 6 added lines over 25 characters appear in it.

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    long_lines = [line.strip() for line in task.gold.added if len(line.strip()) > 25]
    if long_lines and 2 * sum(line in task.instruction for line in long_lines) >= len(long_lines):
        return [Reason("review", "Solution in the instruction (ACC-12)")]
    return []
