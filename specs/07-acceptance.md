# 07 Dataset acceptance

Decide which tasks of a prepared dataset are fit for research use, before the research split is made. Each task runs
the gates of [08-acceptance-gates.md](08-acceptance-gates.md) with Harbor's oracle agent only, and ends with one
verdict.

## Requirements

### Scope

- **ACC-1** Acceptance judges every task in one dataset's `index.jsonl`, whatever its split, before the research split
  (SPLIT-10). The harness's own checks (e.g. that the agent's commits reach the verifier) are out of scope.
- **ACC-2** No model runs; the only agent is the oracle, running the task's solution or a task copy's replacement. A
  model's result never decides acceptance: dropping tasks agents fail would bias every score, and running models on
  eval tasks would spend them.
- **ACC-3** Each task gets one verdict and every reason found; the first row that applies wins:

  | Verdict | When | Then |
  |---|---|---|
  | `drop` | image unavailable (ACC-5), gold fails (ACC-6), no-op passes (ACC-7) | added to `excluded.json` (PREP-17) with `Image unavailable (ACC-5)`, `Gold fails (ACC-6)` or `No-op passes (ACC-7)` |
  | `undecided` | a trial got no reward (ACC-30) | run again (ACC-16); never dropped for this alone |
  | `review` | any other failed gate, unless listed in `reviewed.json` (ACC-31) | by hand: the adapter modifies the task (its benchmark spec), or it goes to `excluded.json` or `reviewed.json` |
  | `pass` | every gate passes | used |

  A task-definition issue (instruction, tests, test ids) is always `review`, never `drop`.
- **ACC-26** A task's benchmark is the dataset's name; in `dev-sanity` (DSN) its stratum. The benchmark spec gives
  the facts acceptance reads from its task dirs (repo dir, base commit, graded tests, patches, image, per-test
  results): DSW-10, SBL-11, SRB-10.

### Running

- **ACC-27** `evalharness accept <benchmark> [--concurrency N]` starts a run, `--resume <run-dir>` resumes one
  (ACC-16), `--regrade <run-dir>` regrades one (ACC-32); exactly one of the three, else the command fails.
  `--concurrency` (default 4) tasks run at once, each its trials one after another.
- **ACC-28** Before the first trial, every task's files are read (an unreadable task fails the run, naming it) and
  linted (ACC-4). Then per task: image pull, 4 online gold runs, no-op run, offline gold run. A `drop`, an
  `undecided` or a failed healthcheck ends the task's runs: every later run would fail the same way. A finished
  task's image and Docker's build cache are removed, so the disk holds only the tasks in progress.
- **ACC-29** Each run is one Harbor trial of the oracle, containers deleted afterwards, in
  `trials/<task-id>/<kind>-<n>-<token>/` (`kind`: `gold`, `offline`, `nop`; `token`: 8 random hex characters per try;
  Harbor's console output in `harbor.log`). The no-op and offline runs use task copies in
  `task-copies/<task-id>/<kind>/`.
- **ACC-30** A trial ending in an error or without a reward is tried again, up to 3 tries, except a verifier timeout:
  no retry (it would time out again), `undecided`. A failed healthcheck in all 3 tries is an ACC-5 `review`; any other
  error (Docker, pull, environment start) in all 3 is an infrastructure error, `undecided`.

### Output

- **ACC-15** Run dir `runs/acceptance-<benchmark>-<YYYYMMDD-HHMMSS>/`:

  ```
  run.json           {"benchmark": ...}, written first
  acceptance.jsonl   one line per finished task: verdict, reasons, probe, trials; the last line per task counts
  accepted.json      {"pass": [ids], "drop": {id: [reasons]}, "review": {...}, "undecided": {...}}, at the end
  trials/            ACC-29
  task-copies/       ACC-29
  ```

  One printed line per task (`[<n>/<total>] <task-id>: <verdict>; <reasons>`) and one summary line. Each `drop` is
  added to the dataset's `excluded.json` with its reason; existing entries are kept.
- **ACC-31** `datasets/<benchmark>/reviewed.json`, by hand: `{"<task-id>": "<reason>"}`, tasks a review kept as they
  are. A listed task's `review` reasons no longer count; its line keeps them under `reviewed`, with the reason.
  `drop` and `undecided` are never reviewed away (a wrong drop is removed from `excluded.json`). An id not in the
  dataset fails the run, naming it.
- **ACC-16** Resume: tasks without a line, or whose last line is `undecided`, are checked again; lines are appended.
- **ACC-32** Regrade: every task with a line is judged again by the current gates from its trials' evidence, without
  pulling, running a trial or calling Docker, so a gate fix reaches a finished run.
  - Kept from the last line: the pull error and the trials (outcome, reward, error, verifier time). Read again: task
    files, `reviewed.json`, lint, and the no-op trial's probe and per-test results. Trial dirs are found in the given
    run dir, wherever it is now.
  - Each task gets a new line with `"regraded": true`; outputs as ACC-15. Tasks without a line stay unchecked.
  - A missing task or trial dir fails the run, naming it, before any line is written. Changed task files (a new
    `prepare`, an adapter change) need a new run; a regrade doesn't detect them.

## Scenarios

- **Precedence** (ACC-3): a `drop` reason and a `review` reason → `drop`, both kept.
- **Definition flags only** (ACC-3, 10–14, 19–22): hidden interface and snapshots flagged, every trial gate passes →
  `review`, never `drop`.
- **Infrastructure** (ACC-3, 30): every try of a gold run ends in an infrastructure error → `undecided` after 3.
- **Verifier timeout** (ACC-30): a gold run times out in the verifier → `undecided` after that one try.
- **Healthcheck** (ACC-5, 30): every try fails the healthcheck → `review`; no further runs.
- **Reviewed** (ACC-31): a task with embedded media listed in `reviewed.json` → `pass`, reasons kept under `reviewed`;
  unlisted → `review`.
- **Reviewed drop** (ACC-31): a listed task whose gold fails → still `drop`.
- **Stale review** (ACC-31): `reviewed.json` names an id not in `index.jsonl` → the run fails naming it.
- **Resume** (ACC-16): 3 of 5 tasks have lines, one `undecided` → that one and the 2 others run.
- **Regrade** (ACC-32): a P2P test failed in the no-op run, the grader's lookup is then fixed → `pass`, a new line
  with `"regraded": true` and the same trials, `accepted.json` rewritten; no trial, no Docker call.
- **Regrade keeps outcomes** (ACC-32): gold-failing `drop` stays `drop`, infrastructure `undecided` stays
  `undecided`, a task without a line gets none.
- **Regrade moved run** (ACC-32): run dir moved → its trial dirs are found in the new place.
- **Regrade missing trial** (ACC-32): a trial dir is gone → fails naming task and dir; nothing written.
- **Dev-sanity** (ACC-26): a `dev-sanity` task from Live is read with Live's facts.
