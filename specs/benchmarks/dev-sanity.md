# Adapter: dev-sanity

A fixed subset of the dev tasks of three prepared datasets, run as one dataset to pre-screen harness features
(notes D28, D99). Unlike the other adapters it has no upstream: it copies task dirs from the local datasets.

## Requirements

- **DSN-1** Dataset name `dev-sanity`. Sources: the prepared datasets `deepswe` (DSW), `swe-rebench-07-2026` (SRB)
  and `swe-bench-live-multilang` (SBL) under `datasets/`. Their pins (DSW-1, SRB-1, SBL-1) and the task list of
  DSN-2 pin this dataset (PREP-2). `prepare dev-sanity` fetches nothing and needs no Harbor.
- **DSN-2** The tasks, by source:

  | Source | Tasks |
  |---|---|
  | `deepswe` | `katex-multicolumn-array-spans`, `koota-deferred-mutation-buffer`, `kysely-window-grouping-helpers`, `testem-bail-on-test-failure` |
  | `swe-rebench-07-2026` | `danny-avila__LibreChat-13166`, `facebook__lexical-8676`, `promptfoo__promptfoo-9313` |
  | `swe-bench-live-multilang` | `Automattic__mongoose-15534`, `TanStack__form-1664`, `aralroca__next-translate-1259`, `grommet__grommet-7709`, `katspaugh__wavesurfer.js-4166`, `monkeytypegame__monkeytype-6830`, `nodejs__undici-5000`, `playcanvas__engine-9002`, `preactjs__preact-3855`, `vueuse__vueuse-5336`, `webdriverio__webdriverio-14672` |

- **DSN-3** Expected task count: 18 (PREP-5).
- **DSN-4** Every listed task MUST be in its source's `index.jsonl` and `dev` list (`split.json`), and its task dir
  MUST exist; otherwise `prepare` fails naming the task and the source (PREP-6). A source without `index.jsonl` or
  `split.json` fails naming the source to prepare first.
- **DSN-5** Task id = the source's task id. The task dir is copied byte for byte: the run gets exactly what a run on
  the source dataset gets (PREP-8, PREP-15).
- **DSN-6** Stratum = the source dataset name. `dev_fraction` 1.0 (SPLIT-9): every task is in `dev`, `eval` is empty.

## Scenarios

- **Fresh** (DSN-1..3, 5, 6): fake sources holding the listed tasks plus others → `prepare dev-sanity` → 18 tasks,
  each dir identical to its source's, strata = source names, split 18 / 0.
- **Not in dev** (DSN-4): a listed task in its source's `eval` list → `prepare` fails naming the task and source.
- **Source missing** (DSN-4): `swe-bench-live-multilang` not prepared → `prepare` fails naming it.
- **Task dir missing** (DSN-4): a listed task in the index but without its dir → `prepare` fails naming it.
