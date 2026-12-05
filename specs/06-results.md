# 06 Results

Record every trial's result (solved, tokens, turns) in one file the analysis phase reads directly, and keep each
attempt's full logs. EvalHarness does no analysis itself.

## Requirements

- **RES-1** Run dir layout:

  ```
  runs/<name>-<YYYYMMDD-HHMMSS>/
    setup.yaml               exact copy of the run setup
    pi-agent/                Pi agent dir (AGENT-3)
    trials/<trial-id>/
      attempt-<n>/           one Harbor trial: logs, Pi session, verifier output
      outcome.json           trial record, written once the trial has a final outcome
    results.jsonl            all trial records
    summary.json             counts and totals
  ```

- **RES-2** Run dirs are not versioned with the project.
- **RES-3** A trial record has exactly these fields:

  ```json
  {"trial_id": "instance_NodeBB__NodeBB-00c7...-vnan__r1", "task": "instance_NodeBB__NodeBB-00c7...-vnan",
   "reward": 1.0, "input_tokens": 7333873, "cache_read_tokens": 6817536, "output_tokens": 45678, "turns": 113,
   "error": null}
  ```

  `reward` is 1.0 (`passed`), 0.0 (`failed`) or `null` (`error`); the outcome is not stored separately. `error` is
  `"<class>: <message>"` (class from EXEC-6) for `error` trials, else `null`.
- **RES-4** Token and turn counts come from `pi-session.jsonl` of the trial's last attempt (AGENT-14):
  `turns` = number of model replies; `output_tokens` = sum of output tokens, thinking included; `input_tokens` = sum
  of all prompt tokens, cached or not (Pi `input + cacheRead + cacheWrite`); `cache_read_tokens` = the part served
  from cache (Pi `cacheRead`).
- **RES-5** For an `error` trial, counts are filled in if its last attempt has a Pi session, else `null`.
- **RES-6** `results.jsonl` holds one record per trial with a final outcome, in EXEC-4 order, rebuilt from the
  `outcome.json` files at the end of every invocation.
- **RES-7** A trial's files are in `trials/<trial_id>/`; its last attempt is the highest `attempt-<n>`.
- **RES-8** `summary.json`, computed from `results.jsonl` and rebuilt with it:

  ```json
  {"trials": 135, "passed": 41, "failed": 90, "error": 2, "input_tokens": 98765432,
   "cache_read_tokens": 91234567, "output_tokens": 3456789, "turns": 4321}
  ```

  `trials` = all planned trials (tasks × repetitions), finished or not. Totals sum the records, `null` as 0.
- **RES-9** The summary has no rates, means or other statistics.

## Scenarios

- **Complete** (RES-6, 8): uninterrupted run → `results.jsonl` has `trials` lines; `passed + failed + error =
  trials`.
- **Interrupted** (RES-6, 8, EXEC-16): stopped after 133 of 135 trials → 133 lines, `trials` = 135, counts sum to
  133.
- **Retried** (RES-4, 7): attempt 1 `error`, attempt 2 `passed` → reward 1.0, counts from attempt 2 only,
  `attempt-1/` kept.
- **Error before agent** (RES-5): every attempt failed at image pull → `reward`, tokens, `turns` all `null`;
  `error` names the environment error.
