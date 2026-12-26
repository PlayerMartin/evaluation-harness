# Adapter: extension-sanity

A few quick dev tasks to check that an extension works as its spec says, before any longer run. Derived like
`dev-sanity`. It measures nothing: one repetition of four tasks says nothing about success or cost.

## Requirements

- **EXT-1** Dataset name `extension-sanity`. Sources, pinning and `prepare` as DSN-1, with the task list of EXT-2.
- **EXT-2** The tasks: at least one per source, each solved 5 of 5 times by the DeepSeek dev baseline in 10 minutes or
  less on average, so a failed trial is a reason to look at the extension. The list is fixed.

  | Source | Tasks |
  |---|---|
  | `deepswe` | `ts-pattern-match-each` |
  | `swe-rebench-07-2026` | `ueberdosis__tiptap-7896`, `vuejs__core-14877` |
  | `swe-bench-live-multilang` | `less__less.js-4349` |

- **EXT-3** Expected task count: 4 (PREP-5).
- **EXT-4** Checks, copying, task ids, strata and split as DSN-4, DSN-5 and DSN-6.

## Scenarios

- **Fresh** (EXT-1..4): fake sources holding the listed tasks plus others → `prepare extension-sanity` → 4 tasks, each
  dir identical to its source's, strata = source names, split 4 / 0.
