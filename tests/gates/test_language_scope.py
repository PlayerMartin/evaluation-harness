"""Tests for the ACC-33 gate (language scope)."""

from gate_helpers import diff, evidence, make_task, texts

from evalharness.acceptance.gates import language_scope


def flags(gold_paths: tuple[str, ...], test_paths: tuple[str, ...]) -> list[str]:
    gold = "".join(diff(path, added=("x",)) for path in gold_paths)
    test = "".join(diff(path, added=("x",)) for path in test_paths)
    return texts(language_scope.reasons(make_task(gold_patch=gold, test_patch=test), evidence()))


def test_language_scope() -> None:
    """Language scope (ACC-33): a Python fix graded by a Python test -> flagged, naming both; a JS fix with JS
    tests -> not."""
    assert flags(("multiqc/report.py", "multiqc/assets/toolbox.js"), ("tests/test_renaming.py",)) == [
        "Language scope (ACC-33): multiqc/report.py, tests/test_renaming.py"
    ]
    assert flags(("src/lib.ts",), ("test/lib.test.ts",)) == []


def test_language_scope_edge_cases() -> None:
    """Gate edge cases (ACC-33): another language in either patch, in any case, beside JS; not JS/TS dialects, shell
    runners, data, styles, snapshots or docs."""
    assert flags(("bin/onboard.js", "orchestrator/runner.py"), ("test/onboard.test.js",)) == [
        "Language scope (ACC-33): orchestrator/runner.py"
    ]
    assert flags(("src/addon.c", "include/sech.h", "lib/index.js"), ("test/test.js",)) == [
        "Language scope (ACC-33): include/sech.h, src/addon.c"
    ]
    assert flags(("src/lib.js",), ("test/Helper.JAVA",)) == ["Language scope (ACC-33): test/Helper.JAVA"]
    assert flags(("cmd/main.go",), ("cmd/main_test.go",)) == ["Language scope (ACC-33): cmd/main.go, cmd/main_test.go"]
    js_like = ("a.js", "b.jsx", "c.ts", "d.tsx", "e.mjs", "f.cjs", "g.mts", "h.cts", "i.vue", "j.svelte", "k.d.ts")
    assert flags(js_like, ("test.sh", "test/cases.json", "test/__snapshots__/a.snap")) == []
    assert flags(("styles/a.less", "README.md", "package.json", "src/page.html"), ("test/case.yml",)) == []
    # A language in a file's name, not its extension.
    assert flags(("src/python-utils.ts", "src/c.ts"), ("test/go.test.ts",)) == []
