"""Tests for the ACC-18 gate (test results agree with the labels)."""

from gate_helpers import F2P, GOLD, NOP, P2P, diff, evidence, make_probe, make_task, texts, trial

from evalharness.acceptance.gates import labels


def flags(f2p: tuple[str, ...], test_patch: str, passing: tuple[str, ...]) -> list[str]:
    """The no-op run's results: the F2P tests in `passing` pass, the rest fail; P2P tests pass."""
    task = make_task(f2p=f2p, p2p=(), test_patch=test_patch)
    results = {f"f2p:{t}": t in passing for t in f2p}
    return texts(labels.reasons(task, evidence(*GOLD, NOP, probe=make_probe(), nop_results=results)))


def test_labels_edge_cases() -> None:
    """Gate edge cases (ACC-18): both labels wrong; no per-test results; a no-op without 0.0 isn't judged here."""
    task = make_task()
    wrong = {f"f2p:{F2P[0]}": True, f"p2p:{P2P[0]}": False}
    assert texts(labels.reasons(task, evidence(*GOLD, NOP, probe=make_probe(), nop_results=wrong))) == [
        f"Wrong labels (ACC-18): F2P passes without the fix: {F2P[0]}",
        f"Wrong labels (ACC-18): P2P fails without the fix: {P2P[0]}",
    ]
    assert texts(labels.reasons(task, evidence(*GOLD, NOP, probe=make_probe()))) == [
        "Wrong labels (ACC-18): no per-test results in the no-op run"
    ]
    assert texts(labels.reasons(task, evidence(*GOLD, trial("nop-1", 1.0)))) == []
    infrastructure = trial("nop-1", None, outcome="infrastructure", error="RuntimeError")
    assert texts(labels.reasons(task, evidence(*GOLD, infrastructure))) == []


def test_f2p_passing_beside_the_fix() -> None:
    """ACC-18: F2P tests passing without the fix aren't flagged while an F2P test of the test patch fails without
    it, by its title or its file's name; flagged, with the failing ones, when none does."""
    ws = diff("test/websocket.spec.ts", added=("it('proxies upgrade requests', () => {});",))
    old = ("router > matches paths", "logger > returns console")
    assert flags(("proxy > proxies upgrade requests", *old), ws, passing=old) == []  # by title
    assert flags(("WebSocket proxy > handles close", *old), ws, passing=old) == []  # by file name, any case
    unrelated = ("env > reads HOME", *old)
    assert flags(unrelated, ws, passing=old) == [
        "Wrong labels (ACC-18): F2P passes without the fix: router > matches paths",
        "Wrong labels (ACC-18): F2P passes without the fix: logger > returns console",
        "Wrong labels (ACC-18): F2P fails without the fix, not from the test patch: env > reads HOME",
    ]


def test_f2p_passing_edge_cases() -> None:
    """Gate edge cases (ACC-18): a snapshot's test by its file name; not a generic file name, a short or template
    title, or a test that passes without the fix."""
    snapshot = diff("src/__tests__/__snapshots__/FileInput-test.tsx.snap", added=("x",))
    assert flags(("FileInput disabled", "Box renders"), snapshot, passing=("Box renders",)) == []
    generic = diff("test/index.test.js", added=("it(`renders ${name}`, () => {}); it('ok', () => {});",))
    assert flags(("index renders ok", "a > b"), generic, passing=("a > b",)) == [
        "Wrong labels (ACC-18): F2P passes without the fix: a > b",
        "Wrong labels (ACC-18): F2P fails without the fix, not from the test patch: index renders ok",
    ]
    own = diff("test/a.test.js", added=("it('parses dates', () => {});",))
    assert flags(("suite > parses dates",), own, passing=("suite > parses dates",)) == [
        "Wrong labels (ACC-18): F2P passes without the fix: suite > parses dates"
    ]


def test_f2p_from_any_test_style() -> None:
    """Gate edge cases (ACC-18): a test of the patch is recognized in any framework's style: a `testName` literal, an
    exported test function, a hyphenated file name; an unrelated id sharing only a short word is not."""
    old = ("router > matches paths",)
    rule = diff("__tests__/auto-toc.test.ts", added=("{ testName: 'No TOC markers present', before: '', after: '' },",))
    assert flags(("Auto Table of Contents No TOC markers present", *old), rule, passing=old) == []
    lib0 = diff("tests/map-conflicts.tests.js", added=("export const testAllowModeIgnores = _tc => {",))
    assert flags(("mapConflicts.testAllowModeIgnores", *old), lib0, passing=old) == []  # by its name
    assert flags(("mapConflicts.testOther", *old), lib0, passing=old) == []  # by its file's name
    short = diff("test/a.test.js", added=("const ok = 'utf-8';",))
    assert flags(("env > reads utf-8 ok", *old), short, passing=old) == [
        "Wrong labels (ACC-18): F2P passes without the fix: router > matches paths",
        "Wrong labels (ACC-18): F2P fails without the fix, not from the test patch: env > reads utf-8 ok",
    ]
