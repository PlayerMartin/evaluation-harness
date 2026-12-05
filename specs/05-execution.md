# 05 Execution

Run every trial of a setup, classify each as passed, failed or error, and let an interrupted run continue.
Infrastructure problems and broken harness runs are errors, so they never count as model failures. Errors are
recorded, never retried automatically.

## Requirements

### Trials

- **EXEC-1** Trials = every task of the selected split × repetitions `1..repetitions`; trial id `<task-id>__r<k>`.
- **EXEC-2** Each attempt is exactly one Harbor trial, with the task dir as prepared and the Pi agent of 04.
- **EXEC-3** At most `concurrency` attempts run at once.
- **EXEC-4** Trials start in a fixed order: by task id, then numeric repetition.
- **EXEC-18** Before any trial, `run` fails if the dataset isn't prepared or a selected task dir is missing.

### Outcomes

- **EXEC-5** Each attempt has one outcome: `error` if any EXEC-6 condition holds; otherwise `passed` (reward 1.0) or
  `failed` (reward 0.0). `failed` covers what the agent does to itself and still leaves something to grade: turn
  limit, agent timeout, stopping early, a wrong solution.
- **EXEC-6** An attempt is `error` when one of these holds, even if the verifier gave a reward. The first match in
  this order names the class; *infra* classes are listed for a re-run (RES-10), *agent* classes are the harness's
  result:
  1. *harbor* (infra): Harbor wrote no result;
  2. *environment* (infra): failure before the agent starts (image pull or build, container start);
  3. *provider* (infra): the session's last reply has stop reason `error` from HTTP 429/5xx (after Pi's retries)
     or a connection failure (no status);
  4. *request* (agent): the last reply has stop reason `error` from any other provider response (e.g. context
     overflow);
  5. *length* (agent): the last reply has stop reason `length` (it hit `max_tokens`);
  6. *extension* (agent): Pi exited non-zero (AGENT-15), e.g. an extension failed to load or killed Pi. The turn
     limit exits 0; an agent timeout leaves no exit code;
  7. *verifier* (infra): no reward, or a reward other than 0.0 or 1.0;
  8. *harbor* (infra): any other Harbor exception than the agent timeout.
- **EXEC-19** Classification reads only the attempt dir (RES-1), so it can be repeated over a finished run without
  running anything.
- **EXEC-20** Warnings never change an outcome; they go to the run log (RES-10): Harbor's `trial.log` reports a
  failed collect hook; Pi's stderr has an `Extension error` (an extension threw; Pi carried on without it).

### Final outcome

- **EXEC-7** *Removed* (automatic retries).
- **EXEC-8** A trial's final outcome is that of its last attempt.
- **EXEC-9** `error` trials count as neither passed nor failed.

### Resume

- **EXEC-10** `run <setup.yaml>` always starts a new run in a new run dir.
- **EXEC-11** `run <run-dir>` resumes using the setup copy in the run dir, never the original file.
- **EXEC-12** On resume, trials with no outcome run again; all others, `error` included, are skipped. A manual
  re-run of an `error` trial: delete its `outcome.json`, then resume.
- **EXEC-17** A new attempt is numbered one above the highest existing `<n>` of the `attempt-<n>-<token>` dirs,
  cancelled ones included. `<token>` is 8 random hex chars, new per attempt: the dir name is Harbor's `trial_name`,
  which names the attempt's Docker Compose projects, so it must be unique across concurrent trials and runs.
- **EXEC-13** Resume trusts the run dir; it does not check whether tasks, extensions or Pi changed.

### Interruption

- **EXEC-14** On Ctrl-C no new attempt starts; running attempts are cancelled and their containers removed.
- **EXEC-15** A cancelled attempt records no outcome, so its trial runs again on resume.
- **EXEC-16** Results (RES-6, RES-8) are written for finished trials, also after an interruption.

## Scenarios

- **Solved** (EXEC-5): agent fixes the task, verifier gives 1.0 → `passed`.
- **Turn limit** (EXEC-5, AGENT-11): hits the turn limit with a wrong patch, reward 0.0 → `failed`, not `error`.
- **Provider error** (EXEC-6): session ended on HTTP 503 after Pi's retries, verifier gave 0.0 → `error`
  (`provider`).
- **Thinking-only reply** (EXEC-6, 12): a reply spends all of `max_tokens` on thinking, Pi ends → `error`
  (`length`), not re-run on resume.
- **Resume** (EXEC-12, 17): interrupted with 10 passed/failed, 1 `provider` error, 2 `length` errors, 4 without
  outcome (cancelled) → `run <run-dir>` runs exactly those 4; each new attempt is numbered after the cancelled one.
- **Edited setup** (EXEC-11): setup file edited after the run started → resume uses the copy in the run dir.
- **Interrupt** (EXEC-14–16): Ctrl-C with 3 attempts running → no new attempt, 3 containers removed, those 3 trials
  have no outcome, results cover the trials that had finished.
