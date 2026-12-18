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
  limit, agent timeout, a reply that hits `max_tokens` (stop reason `length`; a deployed model has a reply cap too),
  stopping early, a wrong solution.
- **EXEC-6** An attempt is `error` when one of these holds, even if the verifier gave a reward. The first match in
  this order names the class. Every class is an infrastructure error, a problem on EvalHarness's side, never the
  model's result; each is listed for a re-run (RES-10):
  1. *harbor*: Harbor wrote no result;
  2. *environment*: failure before the agent starts (image pull or build, container start);
  3. *provider*: the session's last reply has stop reason `error` from HTTP 429/5xx (after Pi's retries)
     or a connection failure (no status);
  4. *request*: the last reply has stop reason `error` from any other provider response (e.g. context
     overflow);
  5. *extension*: Pi exited non-zero (AGENT-15), e.g. an extension failed to load or killed Pi. The turn
     limit exits 0; an agent timeout leaves no exit code;
  6. *verifier*: no reward, or a reward other than 0.0 or 1.0;
  7. *harbor*: any other Harbor exception than the agent timeout.
- **EXEC-19** Classification reads only the attempt dir (RES-1), so it can be repeated over a finished run without
  running anything.
- **EXEC-20** Warnings never change an outcome; they go to the run log (RES-10): Harbor's `trial.log` reports a
  failed collect hook; Pi's stderr has an `Extension error` (an extension threw; Pi carried on without it); the
  session's last reply has stop reason `length` (cut at `max_tokens`, which ends the run: still `failed`, EXEC-5, but
  otherwise it looks like a plain wrong solution).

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

### Regrade

Grade finished trials again with the verifier of the dataset as prepared now, without running the agent.

- **EXEC-21** `regrade <run-dir> [--concurrency N]` regrades every trial of the run (EXEC-1, from the setup copy,
  EXEC-11) whose trial dir has no `outcome.json`. That is the only selection: to regrade a trial, rename its
  `outcome.json` (e.g. `outcome.old.json`); regrade never renames or deletes it. `--concurrency` replaces the
  setup's `concurrency` for this invocation (EXEC-3).
- **EXEC-22** The source is the trial's last attempt (RES-7). It is regraded only if its own outcome (EXEC-5, 6) is
  `passed`, `failed` or a `verifier` error: then the agent finished and its patch is saved. Otherwise (no attempt,
  or any other error class) the trial is skipped: no new attempt, no outcome, one line
  `<trial-id> not regraded (<class>)`; a later `run <run-dir>` runs it again (EXEC-12).
- **EXEC-23** A regrade is a new attempt (number as EXEC-17): `harbor trials regrade <source> -p <task-dir>
  -o <trial-dir> --trial-name <attempt-dir-name>`, console output in its `harbor.log`. Harbor copies the source's
  `agent/` and `artifacts/` and runs only the task's verifier. The source attempt is never changed.
- **EXEC-26** The regrade attempt then holds every metric of the agent run, since analysis reads only the last
  attempt (RES-7):
  - `pi-session.jsonl` is copied from the source (tokens and turns, RES-4);
  - in its `result.json`, `started_at`, `finished_at`, `environment_setup`, `agent_setup` and `agent_execution`
    are set to the source's (Harbor leaves the three phases `null` and times the regrade itself). Grading fields
    (`verifier`, `verifier_result`, `exception_info`) stay the regrade's. Harbor already keeps `agent_info` and
    `agent_result`.
- **EXEC-24** The regrade attempt's outcome is classified and recorded like any attempt's (EXEC-6, 19, RES-3), and
  `outcome.json` is written; one line per trial as `run` prints.
- **EXEC-25** Before any regrade: Harbor is found, the dataset is prepared and every selected task dir exists
  (EXEC-18). No API key or Pi image is needed. Ctrl-C works as in EXEC-14–16.

### Interruption

- **EXEC-14** On Ctrl-C no new attempt starts; running attempts are cancelled and their containers removed.
- **EXEC-15** A cancelled attempt records no outcome, so its trial runs again on resume.
- **EXEC-16** Results (RES-6, RES-8) are written for finished trials, also after an interruption.

## Scenarios

- **Solved** (EXEC-5): agent fixes the task, verifier gives 1.0 → `passed`.
- **Turn limit** (EXEC-5, AGENT-11): hits the turn limit with a wrong patch, reward 0.0 → `failed`, not `error`.
- **Provider error** (EXEC-6): session ended on HTTP 503 after Pi's retries, verifier gave 0.0 → `error`
  (`provider`).
- **Thinking-only reply** (EXEC-5): a reply spends all of `max_tokens` on thinking, Pi ends, the verifier gives 0.0
  for the empty patch → `failed`, not `error`, no re-run listed; the run log has the warning that the last reply
  was cut at `max_tokens` (EXEC-20).
- **Resume** (EXEC-12, 17): interrupted with 10 passed/failed, 1 `provider` error, 2 `extension` errors, 4 without
  outcome (cancelled) → `run <run-dir>` runs exactly those 4; each new attempt is numbered after the cancelled one.
- **Edited setup** (EXEC-11): setup file edited after the run started → resume uses the copy in the run dir.
- **Regrade selection** (EXEC-21, 22): 3 trials: one with `outcome.json`, one without whose last attempt `failed`, one
  without whose last attempt is an `environment` error → only the second is regraded (new `attempt-2-…`, outcome
  written); the third prints `… not regraded (environment)` and keeps no outcome.
- **Regrade keeps the agent run** (EXEC-24, 26, RES-4): source attempt with a Pi session of 12 turns → the regrade
  attempt has the same `pi-session.jsonl` and the source's trial and phase times; the record has 12 turns and the
  new reward.
- **Regraded agent timeout** (EXEC-6, 26): source ended in `AgentTimeoutError`; Harbor's regrade keeps that
  exception but not `agent_execution` → with the source's `agent_execution` copied, the new reward decides
  (`passed` or `failed`), not `environment`.
- **Regrade concurrency** (EXEC-21): setup `concurrency: 1`, `regrade <run-dir> --concurrency 4` → 4 at a time.
- **Interrupt** (EXEC-14–16): Ctrl-C with 3 attempts running → no new attempt, 3 containers removed, those 3 trials
  have no outcome, results cover the trials that had finished.
