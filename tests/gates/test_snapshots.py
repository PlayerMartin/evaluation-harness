"""Tests for the ACC-21 gate (snapshots)."""

from gate_helpers import diff, evidence, make_task, texts

from evalharness.acceptance.gates import snapshots


def test_snapshots_edge_cases() -> None:
    """Gate edge cases (ACC-21): a `.snap`, anything under `__snapshots__/`, expected `.html`, `.md` and `.svg`
    output are flagged; a test file and test data in another format aren't."""
    changed = (
        "test/a.test.ts.snap",
        "test/__snapshots__/b.txt",
        "test/fixtures/expected.html",
        "tests/expected/page.md",
        "test/icon.svg",
    )
    unflagged = ("test/a.test.ts", "test/cases.json", "test/README.mdx")
    test_patch = "".join(diff(path, added=("x",)) for path in (*changed, *unflagged))
    task = make_task(test_patch=test_patch)
    assert texts(snapshots.reasons(task, evidence())) == [
        "Snapshots (ACC-21): test/__snapshots__/b.txt, test/a.test.ts.snap, test/fixtures/expected.html,"
        " test/icon.svg, tests/expected/page.md"
    ]
