"""ACC-21 Snapshots: the test patch changes a snapshot, so the tests require output the instruction rarely states."""

# Fails: the test patch updates `test/__snapshots__/render.test.js.snap`: the output must match it exactly.

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    snapshots = sorted(p for p in task.test.paths if snapshot_path(p))
    if not snapshots:
        return []
    return [Reason("review", f"Snapshots (ACC-21): {', '.join(snapshots)}")]


def snapshot_path(path: str) -> bool:
    return path.endswith((".snap", ".svg", ".html", ".md")) or "__snapshots__/" in path
