# Feature: goal evaluator

A second session of the same model judges the work when the agent is about to end the run. Extension:
`src/evalharness/extensions/goal_evaluator/`.

## Requirements

- **GOAL-1** The evaluator is a new Pi session with the run's model and thinking level and the tools `read`, `bash`
  and `submit_verdict`. It gets the task prompt, the agent's last message and the path of a file with the complete
  change. It is told to judge whether the implementation completes the task, not to look for as many faults as
  possible: to verify every requirement by running the code, with sample inputs and the edge cases the task implies,
  and to report only confirmed problems. It fixes nothing, and its commands must work without its own files, which are
  discarded.
- **GOAL-2** `submit_verdict` takes `done` and at most 3 `problems`, each with the command that shows it, and ends the
  session. The evaluator has 20 turns (a constant), with fixed notices after turns 10 and 19, and the default `bash`
  timeout of AGENT-17. Without a verdict by then it gets a third notice and at most 2 more turns (a constant), in which
  every call but `submit_verdict` is refused.
- **GOAL-3** The agent and the evaluator share only the evaluator's input (GOAL-1), the repository as the agent left
  it and the message of GOAL-4. Evaluators share nothing with each other.
  - After an evaluation the repository is as before, including ignored files and all git state. Exception:
    `node_modules` is too large to copy, so files added there are removed, but changed or deleted ones stay so.
  - The evaluator's `/tmp` starts empty except for Pi's files and the change file and is deleted afterwards; the
    agent's is put back.
  - The harness's working data is in `/opt/goal-evaluator`, beside Pi (AGENT-2); the verdict is written to
    `/logs/agent/evaluator` (GOAL-5).
  - Processes the evaluator started are killed; the agent's keep running.
  - `bash` and `read` calls of both that name `/logs/agent` (the sessions) or `/opt/goal-evaluator` are refused.
  - Not covered: the rest of the container, such as the home directory, and calls that disguise a refused path.
  - Outside a trial (AGENT-4) the extension does nothing: `/tmp` and the processes there are the user's.
- **GOAL-4** If the verdict is `done` or has no problems, the run ends. Otherwise one message lists the problems and
  the agent continues. At most 3 evaluations per run (a constant); a run ended by the turn limit is not evaluated.
- **GOAL-5** Every verdict is a `custom` entry `goal-evaluator` in the agent's session (AGENT-14). The evaluator's
  sessions are in `attempt-<n>-<token>/agent/evaluator/` and don't count toward the turn limit (AGENT-10) or RES-4.
  Beside them, per evaluation from 1: `change-<k>.diff`, the change it judged, and `verdict-<k>.json`, if it gave one.
- **GOAL-6** An evaluator without a verdict ends the run normally, with a warning (EXEC-20).
- **GOAL-7** After the attempt, `agent/evaluator/metrics.json` holds the evaluators' cost, counted as in RES-4: the
  totals, then one entry per evaluation in order. `done` and `problems` (their number) are `null` without a verdict.
  Without an evaluation there is no such file.

  ```json
  {"input_tokens": 1834211, "cache_read_tokens": 1702400, "output_tokens": 21877, "turns": 31,
   "evaluations": [
     {"done": false, "problems": 1, "input_tokens": 1020110, "cache_read_tokens": 950272, "output_tokens": 12345,
      "turns": 17},
     {"done": true, "problems": 0, "input_tokens": 814101, "cache_read_tokens": 752128, "output_tokens": 9532,
      "turns": 14}]}
  ```

## Scenarios

- **Not done** (GOAL-1..5): the evaluator reports a problem → the agent gets it and continues; at the next stop the
  evaluator says done → the run ends.
- **Nothing left behind** (GOAL-3): the evaluator changes tracked and ignored files, commits, creates a branch, a
  stash and a worktree, adds files to `node_modules` and `/tmp`, and leaves a server running → neither the agent nor
  the next evaluator finds any of it. The agent's file in `/tmp` is hidden from the evaluator and back afterwards.
- **Harness files** (GOAL-3): either side runs `cat` on a file in `/logs/agent` → the call is refused.
- **Metrics** (GOAL-7): two evaluations, the second without a verdict → `metrics.json` has both entries, the second
  with `done: null`, and their sums as totals; the trial record counts only the agent.
- **Late verdict** (GOAL-2, 4): the evaluator still runs commands in turns 20 and 21 → the one in turn 21 is refused; it
  submits a verdict in turn 22 → the verdict counts like any other.
- **No verdict** (GOAL-2, 6): the evaluator ends without `submit_verdict`, also by using up its 2 extra turns → the run
  ends, Pi exits 0, a warning names it.
