# 07 Dataset acceptance

Decide which tasks of a prepared dataset are fit for research use, before the research split is made. Each task runs
the gates of [08-acceptance-gates.md](08-acceptance-gates.md) with Harbor's oracle agent only, and ends with one
verdict. Every gate decides by itself; nothing is left to a manual review.

## Requirements

### Scope

- **ACC-1** Acceptance judges every task in one dataset's `index.jsonl`, whatever its split, before the research split
  (SPLIT-10). The harness's own checks (e.g. that the agent's commits reach the verifier) are out of scope.
- **ACC-2** No model runs; the only agent is the oracle, running the task's solution or a task copy's replacement. A
  model's result never decides acceptance: dropping tasks agents fail would bias every score, and running models on
  eval tasks would spend them.
- **ACC-3** Each task gets one verdict, with the reasons for it; the first row that applies wins:

  | Verdict | When | Then |
  |---|---|---|
  | `drop` | any gate fails (08) | added to `excluded.json` (PREP-17) with its reasons |
  | `undecided` | a trial got no reward (ACC-30) | run again (ACC-16); never dropped for this alone |
  | `pass` | every gate passes | used |

- **ACC-26** A task's benchmark is the dataset's name; in a derived dataset (PREP-1) its stratum. The benchmark spec gives
  the facts acceptance reads from its task dirs (repo dir, base commit, the files the gold and test patches change,
  image, instruction): DSW-10, SBL-11, SRB-10.

### Running

- **ACC-27** `evalharness accept <benchmark> [--concurrency N]` starts a run, `--resume <run-dir>` resumes one
  (ACC-16), `--regrade <run-dir>` regrades one (ACC-32); exactly one of the three, else the command fails.
  `--concurrency` (default 4) tasks run at once, each its trials one after another.
- **ACC-28** Before the first trial, every task's files are read (an unreadable task, e.g. a broken patch, fails the
  run, naming it) and linted (ACC-4). A task the task-file gates drop (ACC-4, 11, 33) runs nothing. Every other
  task: image pull, 4 gold runs, 4 no-op runs. Once a trial makes the task `drop` or `undecided`, its runs end:
  every later run would fail the same way or decide nothing. A finished task's image and Docker's build cache are
  removed, so the disk holds only the tasks in progress.
- **ACC-29** Each run is one Harbor trial of the oracle, containers deleted afterwards, in
  `trials/<task-id>/<kind>-<n>-<token>/` (`kind`: `gold`, `nop`; `token`: 8 random hex characters per try; Harbor's
  console output in `harbor.log`). The no-op runs use a task copy in `task-copies/<task-id>/nop/`.
- **ACC-30** A trial ending in an error or without a reward is tried again, up to 3 tries, except a verifier timeout:
  no retry (it would time out again), `undecided`. A failed healthcheck in all 3 tries is an ACC-5 `drop`; any other
  error (Docker, pull, environment start) in all 3 is an infrastructure error, `undecided`.

### Output

- **ACC-15** Run dir `runs/acceptance-<benchmark>-<YYYYMMDD-HHMMSS>/`:

  ```
  run.json           {"benchmark": ...}, written first
  acceptance.jsonl   one line per finished task: verdict, reasons, HEAD, trials; the last line per task counts
  accepted.json      {"pass": [ids], "drop": {id: [reasons]}, "undecided": {...}}, at the end
  trials/            ACC-29
  task-copies/       ACC-29
  ```

  One printed line per task (`[<n>/<total>] <task-id>: <verdict>; <reasons>`) and one summary line. Each `drop` is
  added to the dataset's `excluded.json` with its reasons joined by `; `; existing entries are kept.
- **ACC-16** Resume: tasks without a line, whose last line is `undecided`, or whose last line is a `pass` lacking a
  run the current rules need (ACC-28) are checked again; a `drop` is final. The runs of the last line that got a
  reward are kept and only the others run (a run that ended in an error runs again); lines are appended.
- **ACC-32** Regrade: every task with a line is judged again by the current gates from its trials' evidence, without
  pulling, running a trial or calling Docker, so a gate change reaches a finished run.
  - Kept from the last line: the pull error and the trials (outcome, reward, error). Read again: task files, lint,
    and the HEAD the first no-op trial printed. Trial dirs are found in the given run dir, wherever it is now.
  - Each task gets a new line with `"regraded": true`; outputs as ACC-15. Tasks without a line stay unchecked.
  - A missing task or trial dir fails the run, naming it, before any line is written. Changed task files (a new
    `prepare`, an adapter change) need a new run; a regrade doesn't detect them.

## Scenarios

- **Precedence** (ACC-3): a `drop` reason and an `undecided` reason → `drop`, with only the drop's reasons.
- **Infrastructure** (ACC-3, 30): every try of a gold run ends in an infrastructure error → `undecided` after 3.
- **Verifier timeout** (ACC-30): a gold run times out in the verifier → `undecided` after that one try.
- **Healthcheck** (ACC-5, 30): every try fails the healthcheck → `drop`; no further runs.
- **Lint** (ACC-4, 28): a lint finding → `drop`, naming it; no trial.
- **Resume** (ACC-16): of 3 tasks with lines one is `undecided`, and a task without a line was added → those 2 run.
- **Resume keeps runs** (ACC-16): `undecided` at nop-2 → gold-1 to nop-1 are kept, nop-2 to nop-4 run.
- **Resume runs left** (ACC-16): a `pass` without nop-4 → only nop-4 runs; a `drop` runs nothing.
- **Regrade** (ACC-32): the first no-op run printed a wrong HEAD, its log then shows the base → `pass`, a new
  line with `"regraded": true` and the same trials, `accepted.json` rewritten; no trial, no Docker call.
- **Regrade keeps outcomes** (ACC-32): gold-failing `drop` stays `drop`, infrastructure `undecided` stays
  `undecided`, a task without a line gets none.
- **Regrade moved run** (ACC-32): run dir moved → its trial dirs are found in the new place.
- **Regrade missing trial** (ACC-32): a trial dir is gone → fails naming task and dir; nothing written.
- **Derived dataset** (ACC-26): a `dev-sanity` or `goal-evaluator-sanity` task from Live is read with Live's facts.
