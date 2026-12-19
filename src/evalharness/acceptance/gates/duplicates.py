"""ACC-14 Duplicates: another task of the dataset has the same repo, base commit and F2P set."""

# Fails: two tasks have the same repo, the same base commit and the same F2P list; both are flagged.

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason


def find(tasks: tuple[AcceptanceTask, ...]) -> dict[str, list[str]]:
    """Per task, the other tasks it duplicates."""
    groups: dict[tuple[str, str, frozenset[str]], list[str]] = {}
    for task in tasks:
        if task.f2p:
            groups.setdefault((task.repo, task.base_commit, frozenset(task.f2p)), []).append(task.id)
    found: dict[str, list[str]] = {}
    for ids in groups.values():
        for task_id in ids:
            others = [other for other in ids if other != task_id]
            if others:
                found[task_id] = others
    return found


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    if not evidence.duplicates:
        return []
    return [Reason("review", f"Duplicates (ACC-14): {', '.join(evidence.duplicates)}")]
