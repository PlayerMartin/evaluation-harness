"""The task lists of the sanity datasets, by dataset and source (PREP-18, specs/benchmarks/sanity/)."""

from evalharness.benchmarks.deepswe import adapter as deepswe
from evalharness.benchmarks.swe_bench_live_multilang import adapter as swe_bench_live_multilang
from evalharness.benchmarks.swe_rebench_07_2026 import adapter as swe_rebench_07_2026

SANITY_TASKS: dict[str, dict[str, tuple[str, ...]]] = {
    "dev-sanity": {  # DSN-2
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
    },
    "goal-evaluator-sanity": {  # GES-2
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
    },
    "goal-evaluator-sanity-glm": {  # GEG-1
        deepswe.NAME: (
            "arktype-json-schema-refs-dependencies",
            "dynamodb-toolbox-lazy-recursive-schemas",
            "katex-multicolumn-array-spans",
            "meriyah-explicit-resource-declarations",
            "obsidian-linter-link-format-conversion",
            "testem-bail-on-test-failure",
            "ts-pattern-match-each",
        ),
        swe_rebench_07_2026.NAME: (
            "danny-avila__LibreChat-13166",
            "mikro-orm__mikro-orm-7799",
        ),
        swe_bench_live_multilang.NAME: (
            "katspaugh__wavesurfer.js-4166",
            "sveltejs__svelte-16278",
            "sveltejs__svelte-16649",
            "withastro__starlight-3293",
        ),
    },
    "extension-sanity": {  # EXT-2
        deepswe.NAME: ("ts-pattern-match-each",),
        swe_rebench_07_2026.NAME: (
            "ueberdosis__tiptap-7896",
            "vuejs__core-14877",
        ),
        swe_bench_live_multilang.NAME: ("less__less.js-4349",),
    },
}
