"""Tests for the ACC-13 gate (patch scope) and the test-path rule it uses."""

from gate_helpers import GOLD_PATCH, diff, evidence, make_task, texts

from evalharness.acceptance.gates import patch_scope
from evalharness.acceptance.shared import is_test_path


def test_test_paths() -> None:
    """ACC-13: test folders, test file names and test runner configs are test paths; other files are not."""
    tests = ["lib/__tests/a.js", "src/a.test.ts", "test.sh", "ts/test.tsconfig.json", "vitest.new.config.ts"]
    tests += ["packages/x/jest.config.js", "karma.conf.js", ".mocharc.yml", "a/__snapshots__/b.snap"]
    assert all(is_test_path(p) for p in tests)
    assert not any(is_test_path(p) for p in ["vite.config.ts", "scripts/build-tests.mjs", "src/testing.ts"])


def test_patch_scope_edge_cases() -> None:
    """Gate edge cases (ACC-13): a test patch deleting source, a file both patches change; not a runner config, nor
    the gold patch changing a test file the test patch leaves alone."""

    def flags(gold_patch: str, test_patch: str) -> list[str]:
        return texts(patch_scope.reasons(make_task(gold_patch=gold_patch, test_patch=test_patch), evidence()))

    test = diff("test/a.test.js", added=("it('a', () => {});",))
    deletes = test + diff("src/old.js", removed=("module.exports = 1;",))
    assert flags(GOLD_PATCH, deletes) == ["Patch scope (ACC-13): test patch changes src/old.js"]
    assert flags(diff("test/a.test.js", added=("// fixed",)), test) == [
        "Patch scope (ACC-13): gold patch changes test/a.test.js"
    ]
    assert flags(GOLD_PATCH, test + diff("vitest.config.ts", added=("export default {};",))) == []
    assert flags(GOLD_PATCH + diff("test/helpers.js", added=("x();",)), test) == []
