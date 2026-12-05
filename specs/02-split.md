# 02 Split

Divide each dataset into a fixed `dev` part (harness iteration) and `eval` part (final measurement). The split
never changes during the research, and `dev` has the same task mix as `eval`.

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

## Scenarios

- **Small stratum** (SPLIT-2): 4 tasks → 1 in dev (`round_half_up(1.2)`).
- **Half rounds up** (SPLIT-2): 55 tasks → 17 in dev (`round_half_up(16.5)`).
- **Reproducible** (SPLIT-3): same index, fraction and seed; split created, file deleted, created again → identical.
- **Protected** (SPLIT-6): existing `split.json` → `prepare` → file unchanged.
- **Drift** (SPLIT-7): split lists a task missing from the index → `run` fails before any trial, naming the task.
