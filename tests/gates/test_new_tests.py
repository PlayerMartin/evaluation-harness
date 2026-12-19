"""Tests for the ACC-19 gate (new tests not graded)."""

from gate_helpers import diff, evidence, make_task, texts

from evalharness.acceptance.gates import new_tests

FLAGGED = ["New tests not graded (ACC-19)"]


def flags(added: tuple[str, ...], f2p: tuple[str, ...]) -> list[str]:
    task = make_task(test_patch=diff("a.test.js", added=added), f2p=f2p)
    return texts(new_tests.reasons(task, evidence()))


def test_new_test_graded_by_decoded_or_suite_title() -> None:
    """ACC-19: a title is matched decoded and trimmed; a new suite's title matches a suite-level id."""
    assert flags(("test('\\nignores the h\\'X\\' tag', () => {",), ("a.test.js > ignores the h'X' tag",)) == []
    suite = ("  test.describe('with layout', () => {", "    test('single node layout', () => {")
    assert flags(suite, ("a.test.js::with layout [chromium]",)) == []
    assert flags(suite, ("a.test.js::other suite [chromium]",)) == FLAGGED


def test_new_tests_edge_cases() -> None:
    """Gate edge cases (ACC-19): `.only` defines a test; titles from templates or `%` placeholders can't be checked."""
    assert flags(("it.only('adds totals', () => {});",), ("a > other",)) == FLAGGED
    assert flags(("it.only('adds totals', () => {});",), ("a > adds totals",)) == []
    assert flags(("it(`${name} works`, () => {});",), ("a > other",)) == []
    assert flags(("test.each([1, 2])('formats %s', (n) => {});",), ("a > other",)) == []
