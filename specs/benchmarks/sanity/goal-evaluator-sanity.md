# Adapter: goal-evaluator-sanity

A fixed subset of the dev tasks that the DeepSeek baseline fails always or sometimes, run as one dataset to see what
the goal evaluator (features/goal-evaluator.md) does with work that is often wrong. Derived like `dev-sanity`.

## Requirements

- **GES-1** Dataset name `goal-evaluator-sanity`. Sources, pinning and `prepare` as DSN-1, with the task list of GES-2.
- **GES-2** The tasks: every dev task that the DeepSeek dev baseline (5 repetitions, no feature) solved fewer than 5
  times. The list is fixed, a later baseline doesn't change it. By source:

  | Source | Never solved | Solved 1 to 4 times |
  |---|---|---|
  | `deepswe` | `clack-async-autocomplete-options`, `meriyah-explicit-resource-declarations` | `arktype-json-schema-refs-dependencies`, `dynamodb-toolbox-lazy-recursive-schemas`, `katex-multicolumn-array-spans`, `testem-bail-on-test-failure` |
  | `swe-rebench-07-2026` | `Martian-Engineering__lossless-claw-814` | `danny-avila__LibreChat-13166` |
  | `swe-bench-live-multilang` | `code-charity__youtube-3708`, `mozilla__pdf.js-20160`, `sveltejs__svelte-16278`, `sveltejs__svelte-16389`, `sveltejs__svelte-16405`, `thlorenz__doctoc-328`, `unplugin__unplugin-vue-components-858` | `katspaugh__wavesurfer.js-4166`, `sveltejs__svelte-16649` |

- **GES-3** Expected task count: 17 (PREP-5).
- **GES-4** Checks, copying, task ids, strata and split as DSN-4, DSN-5 and DSN-6.

## Scenarios

- **Fresh** (GES-1..4): fake sources holding the listed tasks plus others → `prepare goal-evaluator-sanity` → 17 tasks,
  each dir identical to its source's, strata = source names, split 17 / 0.
