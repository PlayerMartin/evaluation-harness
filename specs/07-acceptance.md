# 07 Dataset acceptance

Which tasks of a prepared dataset are fit for research use. `evalharness accept` runs the gates
(`src/evalharness/acceptance/`). Refined iteratively; undecided points are in [open-questions.md](open-questions.md).

## Scope

- **ACC-1** Acceptance judges the tasks of one prepared dataset: every task in `index.jsonl`, whatever its split,
  before the split that research uses is made (SPLIT-10). Checks of the harness itself are out of scope, e.g. that
  changes the agent commits still reach the verifier (the collect hook): the harness checks them, not each dataset.
- **ACC-2** No model runs. The only agent is Harbor's `oracle`, running the task's `solve.sh` (the gold patch, or a
  task copy's replacement). How an agent model does on a task never decides that task's acceptance: dropping tasks
  agents fail would bias every score, and running models on eval tasks would spend them.
- **ACC-3** Each task ends with one verdict and its reasons. The first row that applies wins; every reason found is
  kept:

  | Verdict | When | Then |
  |---|---|---|
  | `drop` | the task can't be graded as shipped: ACC-5 (image can't be pulled), ACC-6 (gold not passing every online run), ACC-7 (no-op passes) | added to `excluded.json` (PREP-17) by the run, with what went wrong as reason: `Image unavailable (ACC-5)`, `Gold fails (ACC-6)`, `No-op passes (ACC-7)` |
  | `undecided` | a trial got no reward: an infrastructure error in all 3 tries, or a verifier timeout | run again (ACC-16); never dropped for this alone |
  | `review` | any other failed gate, unless the task is in `reviewed.json` (ACC-31) | reviewed by hand, then modified (the adapter changes the task, specified in its benchmark spec), listed in `excluded.json`, or kept and listed in `reviewed.json` |
  | `pass` | every gate passes | used |

  Every issue with the task definition (instruction, tests, test ids) is a `review`, never an automatic `drop`.
- **ACC-30** Trial errors. A trial whose `result.json` names an exception, or that has no reward, is tried again,
  up to 3 tries, except:
  - `VerifierTimeoutError`: not tried again (it would most likely time out again); the task is `undecided`.
  - `HealthcheckError` in all 3 tries: the start checks failed (PREP-16), an ACC-5 `review`, not `undecided`.

  Every other exception (Docker, pulls, environment start) is an infrastructure error.
- **ACC-26** Each task's benchmark is the dataset's name; in `dev-sanity` (DSN) it is the task's stratum, its source
  dataset. The benchmark's spec gives the facts acceptance reads from its task dirs (repo dir, base commit, graded
  tests, patches, image, per-test results): DSW-10, SBL-11, SRB-10.

## Gates

### Environment

- **ACC-4** Valid task files: `harbor lint` with its default rules reports nothing. These rules check that
  `task.toml` parses and has no unknown fields, that the expected files exist, that the verifier runs in its own
  container (`shared-verifier`), that the agent image doesn't copy in tests or the solution
  (`agent-image-test-leak`), that the verifier doesn't install packages or download at grading time
  (`verifier-runtime-install`, `verifier-network-download`), and that the Compose settings are safe (privileged,
  extra capabilities, bind mounts). A finding is an adapter bug: `review`.
- **ACC-5** Image: `docker pull` of the task's image (the `docker_image`, or the Dockerfile's `FROM` image) fails
  in 3 tries: `drop`. Otherwise Harbor builds and starts it in the trials; the healthcheck checks that no commit
  newer than the base is reachable (PREP-16, ACC-30), and the no-op run's probe (ACC-7) that HEAD is the base commit
  and that the image is glibc (`getconf GNU_LIBC_VERSION` prints `glibc`; Pi needs it, AGENT-2). A failed check:
  `review`. A tool the verifier needs (e.g. Live's `python3`) isn't checked: without it every gold run fails (ACC-6).
- **ACC-24** Shipped changes: in the no-op run's probe, `git status --porcelain --untracked-files=no` lists nothing
  but lockfiles (`package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`, in any folder), which package managers rewrite
  on most installs. A listed file is a tracked file changed after the base commit and before the agent starts (a
  half-applied stash, a pre-edited test, a regenerated file); the agent sees it as the repo's state. `review`, naming
  the files.
- **ACC-25** Named branch: every branch the instruction names, matched case-insensitively by
  `\b(?:branch|checkout|switch)\b[^.\n]{0,40}?\b(main|master|develop|trunk)\b` or
  `\b(main|master|develop|trunk)\s+branch\b`, exists in the no-op run's probe (`git rev-parse --verify --quiet
  refs/heads/<name>`). `review` otherwise.

### Grading

- **ACC-6** Gold passes: the oracle agent runs 5 times, 4 times as the task is and once with the verifier offline
  (a task copy with `[verifier] network_mode = "no-network"`).
  - The 4 online runs must all get reward 1.0. Otherwise `drop`, flaky (1.0 in some runs only) or broken (never
    1.0): the gold patch is the only proof the task can be solved.
  - The offline run getting 0.0 is `review` (skipped when the task's verifier
    is already offline): the tests need the network, while the agent works offline (AGENT-13),
    so the agent can't run them to check its work.
  - The runs share the machine as research runs do: 4 trials at once (ACC-27). So a test that fails under that load
    (a tight timeout, a race, a duration limit) makes the gold flaky. Fewer CPUs per task slow tests far less than
    other trials running at the same time do.
- **ACC-7** No-op fails: a run that changes no code, on every task, gets reward 0.0. Reward 1.0 means the tests
  pass without a fix: `drop`. The run's patch is not empty: a copy of the task whose `solve.sh`, run by the oracle
  agent in the repo dir, first prints the probe (HEAD, `git status --porcelain --untracked-files=no`, the local
  branches, `getconf GNU_LIBC_VERSION`, and which ACC-8 texts `git grep -F` finds, read from
  `solution/acceptance-texts.txt`) as prefixed lines into Harbor's `agent/oracle.txt`, then creates one empty file,
  `acceptance-nop`. An empty patch would test nothing on Live,
  whose verifier gives it 0.0 without running the tests (SBL-7).
- **ACC-18** Test results agree with the labels: with the gold patch every graded test passes (ACC-6); in the no-op
  run every F2P test must fail and every P2P test must pass, each as the benchmark's own grader judges it (its
  spec). Anything else is `review`, naming the tests: an F2P test that passes without the fix tests nothing (often a
  test that failed by chance in upstream's base run); a P2P test that fails without the fix is mislabelled or
  flaky. The fix is usually to correct the F2P/P2P lists. No per-test results in the no-op run: `review`.
- **ACC-8** Time-dependent test ids: a graded test id (F2P or P2P) holding a duration, a timestamp or a date, i.e.
  a match of `\(\d+(?:\.\d+)?\s?m?s\)`, `\s\d+(?:\.\d+)?\s?ms$` or `\d{4}-\d\d-\d\d[T ]\d\d:\d\d`, is flagged when
  the matched text (without parentheses) is neither in the test patch nor in the base repo (`git grep -F` in the
  no-op run's probe): a title like `retries after 500ms` is in the source and stable, a runtime duration changes from
  run to run, so the test is never found again. `review`: the id or the test is modified (e.g. the duration
  stripped), or the task dropped. Tests whose result depends on machine speed are ACC-6's.
- **ACC-9** Verifier headroom: the slowest online gold run's verifier phase (`result.json` `verifier` start to
  finish) takes at most half the task's `[verifier] timeout_sec`. More is `review`: an agent's patch may be slower
  than the gold one, and trials share the machine, so a task near the limit times out for reasons unrelated to the
  fix. The review may raise the task's verifier timeout.

### Task definition

Every gate here only reads task files and only flags: `review`. "Added lines" of a patch are its `+` lines without
the `+++` header, "removed lines" its `-` lines without `---`. A test path is one with a segment `__tests__`, `__tests`,
`__snapshots__`, `__mocks__`, `__fixtures__`, `test`, `tests`, `spec`, `specs`, `e2e`, `fixture`, `fixtures`,
`testdata` or `test-data`, or a name ending in `.test.<ext>`, `.spec.<ext>`, `-test.<ext>`, `_test.<ext>`
(`<ext>` one of `js`, `jsx`, `ts`, `tsx`, `mjs`, `cjs`, `mts`, `cts`), `.test-d.ts` or `.snap`, or a name
starting with `test.` (e.g. DeepSWE's `test.sh` runner, `test.tsconfig.json`), or a test runner's config:
`vitest.config.<ext>`, `vitest.<name>.config.<ext>` (likewise `jest`, `playwright`), `karma.conf.<ext>` or
`.mocharc*`.

- **ACC-10** Hidden interface: the agent can only guess a name the graded tests need. Only the added lines of a test
  file with an F2P test count: an F2P id names the file, or holds a `describe(`, `it(` or `test(` title (over 3
  characters) the file adds. A name only other tests use decides no reward. Flagged:
  - a name the gold patch's added lines export (`export [default] [async] function|function*|const|let|var|class|
    interface|type|enum <name>`, or a name in `export { ... }`, its alias after `as`), longer than 3 characters,
    not in the gold patch's removed lines, found as a whole word in those added lines and not in the
    instruction (case-insensitive). Comment lines (starting with `//`, `/*` or `*`) and the quoted titles of
    `describe(`, `it(` and `test(` calls don't count: a test that only names it in prose doesn't need it;
  - a file the gold patch creates (`new file mode`), other than `index.*`, that those added lines import
    (`from '...<stem>'` or `require('...<stem>')`, with or without its extension), its stem not in the instruction
    (case-insensitive). Not when the instruction names a folder above the file (the end of that folder's path, at
    least two segments, case-insensitive) in which every file the gold patch changes is new: the instruction asks
    for a new package, whose layout follows the packages beside it.
- **ACC-11** Embedded media: the agent reads the instruction as text and has no network, so it can't see an image or
  video the issue shows. Flagged when the instruction has a Markdown image (`![...](`), an `<img` or `<video` tag, a
  link to a media file (`.png`, `.gif`, `.jpg`, `.jpeg`, `.webp`, `.svg`, `.mp4`, `.mov`, `.webm`) or a GitHub
  upload (`https://github.com/user-attachments/assets/`, which has no extension), case-insensitive. Not inside
  Markdown code (a ```` ``` ```` block or a `` `...` `` span on one line): it shows as text, e.g. an example of the
  image syntax or a test value.
- **ACC-12** Solution in the instruction: at least half of the gold patch's added lines longer than 25 characters
  (stripped) appear verbatim in the instruction.
- **ACC-13** Patch scope: the test patch changes a file that isn't a test path, or the gold patch changes a file the
  test patch changes.
- **ACC-14** Duplicates: another task of the same dataset has the same repo, the same base commit and the same F2P
  list (as a set). Both are flagged, each naming the other. Consecutive fixes of one repo can share a graded test,
  but not their base commit.
- **ACC-19** New tests not graded: the test patch's added lines define tests (`it(`, `test(`, optionally
  `.only`/`.each`/`.concurrent`/`.skip`, with a quoted title holding no `${` or `%`), but no F2P id contains any of
  the titles, so the fix's own tests decide nothing. A title is read as the string it is: its backslash escapes
  decoded (`\n` a newline, `\t` a tab, any other escaped character itself) and its ends trimmed, as test ids show
  it. The title of a `describe(` the added lines define counts too: some runners name a test only by its suite
  (e.g. `file::suite [browser]`), and a new suite holds only new tests.
- **ACC-20** Ids defined by the fix: a quoted string in the gold patch's added lines, starting with a capital and
  at least 7 characters of letters, digits, `_`, space, `.` or `-`, is part of an F2P id but in neither the test
  patch nor the instruction (case-insensitive). The agent's own choice of that string (e.g. a rule's display name
  naming its test suite) decides whether the tests are found.
- **ACC-21** Snapshots: the test patch changes a `.snap` file, a file under `__snapshots__/`, or an `.svg` or
  `.html` file, so the tests require exact output, which the instruction rarely states.
- **ACC-22** Dependency change: the gold patch changes a `package-lock.json`, `yarn.lock` or `pnpm-lock.yaml`, or a
  `package.json` line of the form `"<package>": "<version>"` with a version starting with a digit, `^` or `~`. The
  agent works offline and can't install it, so it can't build or test the target state. The key `version` is the
  package's own version, not a dependency: a new package's `"version": "0.0.0"` is not flagged.

## Limitations

Not checked, reported with the results:

- Weak tests: a partial or trivial fix can pass, and a brittle test (e.g. a mock missing a method) can fail a valid
  fix that differs from the gold one. The benchmark's limitation.
- Truncated ids: some test reporters shorten long names or printed values with `…`, and upstream recorded the
  shortened text as the id. Grading still finds them while the reporter cuts the same way; a cut that changes shows
  as gold failing (ACC-6), and two tests cut to the same id would be graded as one.
- Date-dependent tests: a test that breaks between acceptance and a later run shows as gold failing then.
- Agent tests named like graded ones (SBL-7).
- Graded tests unrelated to the fix: an F2P test that tests something else (e.g. it failed at the base commit for
  another reason and passed after it) rewards nothing the instruction asks for. Found only by manual review.

## Running

- **ACC-27** `evalharness accept <benchmark> [--concurrency N]` starts a run; `evalharness accept --resume
  <run-dir>` resumes one (ACC-16). `--concurrency` (default 4) is the number of tasks checked at once; each task
  runs its trials one after another, so at most that many trials run at once.
- **ACC-28** Order: before the first trial, every task's files are read and checked (an unreadable task fails the
  run, naming it, EvalHarnessError) and `harbor lint` runs on all tasks to check. Then, per task: the image pull,
  the 4 online gold runs, the no-op run, the offline gold run. A `drop` or `undecided` ends the task's runs early.
  When the task is done, its pulled image and Docker's build cache (`docker builder prune --force`) are removed, so
  the disk holds only the images of the tasks in progress.
- **ACC-29** Trials: `harbor trials start -c <config>` with the oracle agent and `environment: {type: docker,
  delete: true}`, into `trials/<task-id>/<kind>-<n>-<token>/` of the run dir (`kind`: `gold`, `offline`, `nop`;
  `token`: 8 random hex characters, new for every try; Harbor's console output in `harbor.log` there). Task copies
  (no-op, offline) are made in `task-copies/<task-id>/<kind>/`.

## Output

- **ACC-15** A run writes to `runs/acceptance-<benchmark>-<YYYYMMDD-HHMMSS>/`: `run.json` (`{"benchmark": ...}`)
  first, then one line per task in `acceptance.jsonl` as each task finishes (its verdict, reasons, image facts,
  rewards and flags), and one printed line per task (`[<n>/<total>] <task-id>: <verdict>; <reasons>`). At the end:
  `accepted.json`, `{"pass": [ids], "drop": {id: [reasons]}, "review": {id: [reasons]}, "undecided": {id:
  [reasons]}}` from the last line of each task, one printed summary line, and each `drop` added to the dataset's
  `excluded.json` with its reason (ACC-3), the entries already there kept.
- **ACC-31** Reviewed tasks: `datasets/<benchmark>/reviewed.json`, written by hand, lists the tasks a manual review
  kept as they are, each with a free-text reason: `{"<task-id>": "<reason>"}`. A listed task's review reasons no
  longer make it `review`; they are kept in its line under `reviewed`, with the reason. Drops and `undecided` are
  never reviewed away: a wrong drop is removed from `excluded.json`. An id that isn't a task of the dataset fails
  the run, naming it.
- **ACC-16** Resume: given its run dir, a run skips the tasks whose last line in `acceptance.jsonl` isn't
  `undecided`, and checks the rest again (new lines appended).

## Scenarios

- **Gold flaky** (ACC-3, 6): online gold rewards 1.0, 1.0, 0.0, 1.0 → `drop`, reason names the flaky gold.
- **Gold broken** (ACC-3, 6): gold rewards 0.0 in every online run → `drop`.
- **Gold needs network** (ACC-6): online gold 1.0 four times, offline 0.0 → `review`, not `drop`.
- **No-op passes** (ACC-3, 7): no-op reward 1.0 → `drop`; `excluded.json` gains the task with reason
  `No-op passes (ACC-7)`, its other entries unchanged.
- **Pull fails** (ACC-3, 5): `docker pull` fails → `drop` with `Image unavailable (ACC-5)`; no trial runs.
- **Precedence** (ACC-3): a task with a `drop` reason and a `review` reason → `drop`, both reasons kept.
- **F2P passes without the fix** (ACC-18): an F2P test passes in the no-op run → `review`, naming the test.
- **P2P fails without the fix** (ACC-18): a P2P test fails in the no-op run, passes with gold → `review`.
- **Duration in an id** (ACC-8): a P2P id `suite > writes a file (102ms)`, `102ms` neither in the test patch nor
  in the repo → `review`, naming the test; `retries after 500ms`, `500ms` in the test patch → not flagged.
- **Shipped changes** (ACC-24): the probe's `git status` lists `test/a.test.js` → `review`, naming it; it lists only
  `package-lock.json` and `packages/x/yarn.lock` → not flagged.
- **Named branch** (ACC-25): instruction "branch from main", the image has only `master` → `review`.
- **Static flags** (ACC-10–14, 19–22): a task for each gate's pattern is flagged, a task without it isn't.
- **Own version** (ACC-22): the gold patch adds a `package.json` whose only version line is `"version": "0.0.0"` →
  not flagged.
- **Hidden interface in prose** (ACC-10): an exported name the test patch uses only in a comment or a test title,
  and a new file in a new package the instruction names → not flagged.
- **Definition flags only** (ACC-3, 10–14, 19–22): hidden interface and snapshots flagged, every other gate passes →
  `review`, never `drop`.
- **Infrastructure** (ACC-3, 4a): every try of a gold run ends in an infrastructure exception → `undecided`, after 3
  tries.
- **Verifier timeout** (ACC-30): a gold run ends in `VerifierTimeoutError` → `undecided` after that one try.
- **Healthcheck** (ACC-30, 5): every try ends in `HealthcheckError` → `review` (ACC-5).
- **Reviewed** (ACC-31): a task flagged for embedded media and listed in `reviewed.json` → `pass`, its reasons kept
  under `reviewed` with the reason; an unlisted task with the same flag → `review`.
- **Reviewed drop** (ACC-31): a task in `reviewed.json` whose gold fails → still `drop`.
- **Stale review** (ACC-31): `reviewed.json` names an id not in `index.jsonl` → the run fails naming it.
- **Resume** (ACC-16): a run dir whose `acceptance.jsonl` holds 3 tasks, one of them `undecided`, of 5 → the
  `undecided` one and the 2 others run.
- **Dev-sanity** (ACC-26): a `dev-sanity` task from Live is read with Live's facts.
