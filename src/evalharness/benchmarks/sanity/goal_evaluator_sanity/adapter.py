"""Task list of goal-evaluator-sanity, copied from prepared datasets (specs/benchmarks/sanity/goal-evaluator-sanity.md)."""

from evalharness.benchmarks.deepswe import adapter as deepswe
from evalharness.benchmarks.swe_bench_live_multilang import adapter as swe_bench_live_multilang
from evalharness.benchmarks.swe_rebench_07_2026 import adapter as swe_rebench_07_2026

NAME = "goal-evaluator-sanity"  # GES-1
EXPECTED_TASKS = 17  # GES-3
# GES-2
TASKS = {
    deepswe.NAME: (
        "arktype-json-schema-refs-dependencies",
        "clack-async-autocomplete-options",
        "dynamodb-toolbox-lazy-recursive-schemas",
        "katex-multicolumn-array-spans",
        "meriyah-explicit-resource-declarations",
        "testem-bail-on-test-failure",
    ),
    swe_rebench_07_2026.NAME: (
        "Martian-Engineering__lossless-claw-814",
        "danny-avila__LibreChat-13166",
    ),
    swe_bench_live_multilang.NAME: (
        "code-charity__youtube-3708",
        "katspaugh__wavesurfer.js-4166",
        "mozilla__pdf.js-20160",
        "sveltejs__svelte-16278",
        "sveltejs__svelte-16389",
        "sveltejs__svelte-16405",
        "sveltejs__svelte-16649",
        "thlorenz__doctoc-328",
        "unplugin__unplugin-vue-components-858",
    ),
}
