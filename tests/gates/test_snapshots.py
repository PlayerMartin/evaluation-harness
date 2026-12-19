"""Tests for the ACC-21 gate (snapshots)."""

from gate_helpers import diff, evidence, make_task, texts

from evalharness.acceptance.gates import snapshots


def test_snapshots_edge_cases() -> None:
    """Gate edge cases (ACC-21): a `.snap`, anything under `__snapshots__/`, expected `.html` and `.svg` output are
    flagged; a test file isn't."""
    changed = ("test/a.test.ts.snap", "test/__snapshots__/b.txt", "test/fixtures/expected.html", "test/icon.svg")
    test_patch = "".join(diff(path, added=("x",)) for path in (*changed, "test/a.test.ts"))
    task = make_task(test_patch=test_patch)
    assert texts(snapshots.reasons(task, evidence())) == [
        "Snapshots (ACC-21): test/__snapshots__/b.txt, test/a.test.ts.snap, test/fixtures/expected.html, test/icon.svg"
    ]
