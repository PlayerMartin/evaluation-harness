"""ACC-13 Patch scope: the test patch changes only test paths, and the gold patch none of its files."""

# Fails: the test patch also changes `src/config.js`, which isn't a test path; or the gold patch edits
# `test/a.test.js`, which the test patch changes too.

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason
from evalharness.acceptance.shared import is_test_path


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    found = []
    not_tests = sorted(f.path for f in task.test.files if not is_test_path(f.path))
    if not_tests:
        found.append(Reason("review", f"Patch scope (ACC-13): test patch changes {', '.join(not_tests)}"))
    shared = sorted(f.path for f in task.gold.files if f.path in task.test.paths)
    if shared:
        found.append(Reason("review", f"Patch scope (ACC-13): gold patch changes {', '.join(shared)}"))
    return found
