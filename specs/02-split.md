# 02 Split

Divide each dataset into a fixed `dev` part (harness iteration) and `eval` part (final measurement). The split is
made once the dataset's tasks are accepted (SPLIT-10), never changes during the research, and `dev` has the same
task mix as `eval`.

## Requirements

- **SPLIT-1** Every task is in exactly one of `dev` and `eval`.
- **SPLIT-2** Stratified by `stratum`: a stratum of `n` tasks puts `round_half_up(dev_fraction × n)` in `dev`, the
  rest in `eval`.
- **SPLIT-3** One `random.Random(seed)` (Python) serves all strata, visited in sorted order. Each stratum's ids are
  sorted, shuffled with it, and the first `k` (SPLIT-2) go to `dev`.
- **SPLIT-4** Defaults: `dev_fraction = 0.3`, `seed = 0`.
- **SPLIT-5** Stored as `datasets/<benchmark>/split.json`; lists sorted. Only `dev` and `eval` define the split;
  the other two fields record how it was made:

  ```json
  {"dev_fraction": 0.3, "seed": 0, "dev": ["<task-id>", "..."], "eval": ["<task-id>", "..."]}
  ```

- **SPLIT-6** No command overwrites or regenerates an existing `split.json`. A new split requires deleting the file.
- **SPLIT-7** `prepare` and `run` MUST fail when `split.json` and `index.jsonl` disagree (task in neither list, in
  both, or not in the index).
- **SPLIT-8** Running `eval` needs no extra flag or confirmation.
- **SPLIT-9** A benchmark spec MAY set its adapter's own `dev_fraction` instead of the default (SPLIT-4); the seed
  stays 0. `split.json` records the fraction used (SPLIT-5).
- **SPLIT-10** The research split is made after acceptance (07-acceptance.md): every task acceptance dropped is in
  `excluded.json` (PREP-17), and no task is `undecided`. Then `split.json` is deleted by hand and
  `prepare` creates it anew over the remaining tasks (SPLIT-2–4, seed 0).
- **SPLIT-11** After that, a task is excluded only if its verifier hangs on agent patches (acceptance runs none, ACC-2),
  never for its solve rate: add it to `excluded.json` (PREP-17) and remove its id from `split.json` by hand, so every
  other task keeps its side. Analysis leaves its finished trials out of every arm.

## Scenarios

- **Small stratum** (SPLIT-2): 4 tasks → 1 in dev (`round_half_up(1.2)`).
- **Half rounds up** (SPLIT-2): 55 tasks → 17 in dev (`round_half_up(16.5)`).
- **Reproducible** (SPLIT-3): same index, fraction and seed; split created, file deleted, created again → identical.
- **Protected** (SPLIT-6): existing `split.json` → `prepare` → file unchanged.
- **Drift** (SPLIT-7): split lists a task missing from the index → `run` fails before any trial, naming the task.
- **After acceptance** (SPLIT-7, 10): `excluded.json` names a task that `split.json` lists → `prepare` fails on the
  drift; `split.json` deleted, `prepare` again → a new split without the excluded task.
- **Excluded after the split** (SPLIT-7, 11): a dev task added to `excluded.json` and removed from `split.json` →
  `prepare` succeeds; every other task keeps its side.
- **Adapter fraction** (SPLIT-2, 9): adapter `dev_fraction` 0.15, strata of 33 and 5 tasks → 5 and 1 in dev
  (`round_half_up(4.95)`, `round_half_up(0.75)`); `split.json` has `"dev_fraction": 0.15`.
