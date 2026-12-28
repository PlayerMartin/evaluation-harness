# Adapter: goal-evaluator-sanity-glm

The counterpart of `goal-evaluator-sanity` for GLM: a fixed subset of the dev tasks that the GLM baseline fails always
or sometimes, run as one dataset to see what the goal evaluator (features/goal-evaluator.md) does with GLM's work.
A derived dataset (PREP-18).

## Requirements

- **GEG-1** The tasks: every dev task that the GLM dev baseline (5 repetitions, no feature) solved fewer than 5 times,
  without the 8 whose required tests check something the task doesn't state: an evaluator that knows only the task
  can't find what is wrong there. The list is fixed, a later baseline doesn't change it. By source:

  | Source | Never solved | Solved 1 to 4 times |
  |---|---|---|
  | `deepswe` | `meriyah-explicit-resource-declarations`, `testem-bail-on-test-failure` | `arktype-json-schema-refs-dependencies`, `dynamodb-toolbox-lazy-recursive-schemas`, `katex-multicolumn-array-spans`, `obsidian-linter-link-format-conversion`, `ts-pattern-match-each` |
  | `swe-rebench-07-2026` | | `danny-avila__LibreChat-13166`, `mikro-orm__mikro-orm-7799` |
  | `swe-bench-live-multilang` | `sveltejs__svelte-16278` | `katspaugh__wavesurfer.js-4166`, `sveltejs__svelte-16649`, `withastro__starlight-3293` |
