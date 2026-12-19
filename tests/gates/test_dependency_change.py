"""Tests for the ACC-22 gate (dependency change)."""

from gate_helpers import diff, evidence, make_task, texts

from evalharness.acceptance.gates import dependency_change

FLAGGED = ["Dependency change (ACC-22)"]


def flags(gold_patch: str) -> list[str]:
    return texts(dependency_change.reasons(make_task(gold_patch=gold_patch), evidence()))


def test_own_version() -> None:
    """Own version (ACC-22): a new package.json whose only version line is its own version is not flagged."""
    package = ("{", '  "name": "alpha",', '  "version": "0.0.0"', "}")
    assert flags(diff("packages/alpha/package.json", added=package, new=True)) == []


def test_dependency_change_edge_cases() -> None:
    """Gate edge cases (ACC-22): every way to name a version or a remote package, every lockfile in any folder; not
    a package of the repo itself, a script, metadata or the package's own version."""
    versions = ('">=4.0.0"', '"~1.2"', '"*"', '"latest"', '"npm:other@1"', '"git+https://h.example/x.git"')
    versions += ('"github:user/x"', '"https://h.example/x.tgz"', '"1.x"')
    for version in versions:
        assert flags(diff("package.json", added=(f'    "dep": {version},',))) == FLAGGED, version
    for lockfile in ("npm-shrinkwrap.json", "packages/a/bun.lockb", "bun.lock", "pnpm-lock.yaml", "yarn.lock"):
        assert flags(diff(lockfile, added=("x",))) == FLAGGED, lockfile
    local = ('    "a": "workspace:*",', '    "b": "file:../b",', '    "build": "tsc -p .",', '  "version": "1.2.0",')
    local += ('    "url": "git://github.com/org/repo.git",', '    "type": "git",', '  "homepage": "https://h.example",')
    local += ('    "node": ">=0.10.0",', '    "npm": ">2.7.0",')
    assert flags(diff("package.json", added=local)) == []
