# 05 Execution

Run every trial of a setup, classify each as passed, failed or error, retry errors, and let an interrupted run
continue. Infrastructure problems and broken harness runs are errors, so they never count as model failures.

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
- **EXEC-6** An attempt is `error` on any of these, even if the verifier gave a reward. Infrastructure classes:
  - *environment*: failure before the agent starts (image pull or build, container start);
  - *verifier*: no reward, or a reward other than 0.0 or 1.0;
  - *harbor*: Harbor itself fails;
  - *provider*: the session's last reply has stop reason `error` from HTTP 429/5xx (after Pi's retries) or a
    connection failure.

  Agent classes:
  - *request*: the last reply has stop reason `error` from any other provider response (e.g. context overflow);
  - *length*: the session's last reply has stop reason `length` (it hit `max_tokens`);
  - *extension*: Pi exited non-zero, other than through the agent timeout or the turn limit (e.g. an extension
    crashed).

### Retries

- **EXEC-7** After an infrastructure-class error the trial gets another attempt, up to `retries` more; the budget
  is fresh in every invocation, including a resume. An agent-class error is final and never retried, so an
  outcome is never re-rolled.
- **EXEC-8** A trial's final outcome is that of its last attempt.
- **EXEC-9** `error` trials count as neither passed nor failed.

### Resume

- **EXEC-10** `run <setup.yaml>` always starts a new run in a new run dir.
- **EXEC-11** `run <run-dir>` resumes using the setup copy in the run dir, never the original file.
- **EXEC-12** On resume, trials with no outcome or an infrastructure-class `error` run again (their `outcome.json`
  is replaced); all others are skipped.
- **EXEC-17** A new attempt is numbered one above the highest existing `attempt-<n>` dir, cancelled ones included.
- **EXEC-13** Resume trusts the run dir; it does not check whether tasks, extensions or Pi changed.

### Interruption

- **EXEC-14** On Ctrl-C no new attempt starts; running attempts are cancelled and their containers removed.
- **EXEC-15** A cancelled attempt records no outcome, so its trial runs again on resume.
- **EXEC-16** Results (RES-6, RES-8) are written for finished trials, also after an interruption.

## Scenarios

- **Solved** (EXEC-5): agent fixes the task, verifier gives 1.0 → `passed`.
- **Turn limit** (EXEC-5, AGENT-11): hits `max_turns` with a wrong patch, reward 0.0 → `failed`, not `error`.
- **Provider error** (EXEC-6, 7): session ended on HTTP 503 after Pi's retries, verifier gave 0.0 → `error`, retried.
- **Thinking-only reply** (EXEC-6, 7): a reply spends all of `max_tokens` on thinking, Pi ends → `error`
  (`length`), not retried, not re-run on resume.
- **Retries exhausted** (EXEC-7, 8): `retries: 2`, image can't be pulled → 3 attempts, final outcome `error`.
- **Resume** (EXEC-12, 17): interrupted with 10 passed/failed, 1 `provider` error, 2 `length` errors, 4 without
  outcome → `run <run-dir>` runs exactly 5 trials; the provider-error trial's new attempt is numbered after its
  earlier ones.
- **Edited setup** (EXEC-11): setup file edited after the run started → resume uses the copy in the run dir.
- **Interrupt** (EXEC-14–16): Ctrl-C with 3 attempts running → no new attempt, 3 containers removed, those 3 trials
  have no outcome, results cover the trials that had finished.
