"""Task list of dev-sanity, a fixed dev subset of prepared datasets (specs/benchmarks/sanity/dev-sanity.md)."""

from evalharness.benchmarks.deepswe import adapter as deepswe
from evalharness.benchmarks.swe_bench_live_multilang import adapter as swe_bench_live_multilang
from evalharness.benchmarks.swe_rebench_07_2026 import adapter as swe_rebench_07_2026

NAME = "dev-sanity"  # DSN-1
EXPECTED_TASKS = 17  # DSN-3
# DSN-2
TASKS = {
    deepswe.NAME: (
        "arktype-json-schema-refs-dependencies",
        "clack-async-autocomplete-options",
        "katex-multicolumn-array-spans",
        "obsidian-linter-link-format-conversion",
        "testem-bail-on-test-failure",
        "ts-pattern-match-each",
    ),
    swe_rebench_07_2026.NAME: (
        "danny-avila__LibreChat-13166",
        "ueberdosis__tiptap-7896",
        "vuejs__core-14877",
    ),
    swe_bench_live_multilang.NAME: (
        "Automattic__mongoose-15534",
        "jhlywa__chess.js-546",
        "katspaugh__wavesurfer.js-4166",
        "less__less.js-4349",
        "openai__openai-agents-js-205",
        "sveltejs__svelte-16526",
        "sveltejs__svelte-16649",
        "withastro__starlight-3293",
    ),
}
