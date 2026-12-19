"""Tests for the ACC-24 gate (shipped changes)."""

from gate_helpers import GOLD, NOP, evidence, make_probe, make_task, texts

from evalharness.acceptance.gates import shipped_changes


def flags(*status: str) -> list[str]:
    return texts(shipped_changes.reasons(make_task(), evidence(*GOLD, NOP, probe=make_probe(status=status))))


def test_shipped_changes() -> None:
    """Shipped changes (ACC-24): a changed test file is flagged, naming it; changed lockfiles alone are not."""
    assert flags(" M test/a.test.js") == ["Shipped changes (ACC-24): M test/a.test.js"]
    assert flags(" M package-lock.json", " M packages/x/yarn.lock") == []


def test_shipped_changes_edge_cases() -> None:
    """Gate edge cases (ACC-24): deleted, staged, quoted and lockfile-like files are flagged; every lockfile isn't."""
    status = (" D src/old.js", "M  src/staged.js", " M yarn.lock.orig", ' M "t/\\303\\274.js"')
    lockfiles = (" M bun.lockb", " M a/npm-shrinkwrap.json", " M bun.lock", " M pnpm-lock.yaml")
    assert flags(*status, *lockfiles) == [
        'Shipped changes (ACC-24): D src/old.js, M  src/staged.js, M yarn.lock.orig, M "t/\\303\\274.js"'
    ]
    assert texts(shipped_changes.reasons(make_task(), evidence(*GOLD))) == []  # no probe: the no-op didn't run
