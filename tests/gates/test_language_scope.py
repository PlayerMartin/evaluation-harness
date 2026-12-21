"""Tests for the ACC-33 gate (language scope)."""

from gate_helpers import evidence, make_task, texts

from evalharness.acceptance.gates import language_scope

NO_JS_TS = "Language scope (ACC-33): the gold patch changes no JS/TS file"


def flags(gold_paths: tuple[str, ...]) -> list[str]:
    return texts(language_scope.reasons(make_task(gold_paths=gold_paths), evidence()))


def test_language_scope() -> None:
    """Language scope (ACC-33): a gold patch without a JS/TS file -> dropped; a JS/TS file beside another language's,
    whatever the tests -> not."""
    assert flags(("docs/a.md", "multiqc/report.py")) == [NO_JS_TS]
    assert flags(("src/addon.c", "include/sech.h", "lib/index.js")) == []
    assert flags(("multiqc/report.py", "multiqc/assets/toolbox.js")) == []


def test_language_scope_edge_cases() -> None:
    """Gate edge cases (ACC-33): every JS/TS extension counts, in any case; other web files and a language in a
    file's name don't."""
    for path in ("a.js", "b.jsx", "c.ts", "d.tsx", "e.mjs", "f.CJS", "g.mts", "h.cts", "k.d.ts"):
        assert flags((path,)) == []
    for path in ("i.vue", "j.svelte", "styles/a.less", "README.md", "package.json", "src/page.html", "src/ts.py"):
        assert flags((path,)) == [NO_JS_TS]
