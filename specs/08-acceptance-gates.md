# 08 Acceptance gates

The checks acceptance (07) runs on every task. A task that fails one is dropped (ACC-3): its reward would not
measure the agent's work, or the task is outside the benchmarks' scope. Every check is mechanical: a fixed rule over
the task files or the oracle's trials, with no threshold tuned on the tasks and no manual review.

Task quality beyond these checks isn't judged: the benchmarks are used as their authors published them. Research
compares harnesses on the same tasks, so an underspecified or hard task is as hard for each of them; only a reward
that is no measurement (an unsolvable, flaky or trivially passing grade) or a task out of scope would bias it.

## Requirements

### Task files

Read from the task files before the image pull; a task these drop runs nothing (ACC-28).

- **ACC-4** Valid task files: Harbor's linter, default rules, reports nothing (task format, tests or solution in the
  agent image, installs or downloads while grading, unsafe container settings). A finding → `drop`, naming it. It is
  an adapter bug: once the adapter is fixed, its entry leaves `excluded.json` by hand.
- **ACC-11** Embedded media: the instruction embeds an image or video (Markdown, HTML) or links a media file or a
  GitHub upload, outside Markdown code → `drop`. The agent reads the instruction as text, offline; image-based
  tasks are out of scope.
- **ACC-33** Language scope: a gold patch that changes no JS/TS file (`.js`, `.jsx`, `.ts`, `.tsx`, `.mjs`, `.cjs`,
  `.mts`, `.cts`) → `drop`: the benchmarks measure JS/TS work, and the reference solution is none. Another
  language beside a JS/TS file is no drop: the agent may solve the task in JS/TS alone. The adapters already keep
  only the tasks upstream labels TS or JS; this catches a wrong label.

### Image

- **ACC-5** Image → `drop` when it isn't pullable in 3 tries; when a trial fails Harbor's healthcheck in every try
  (a commit newer than the base is reachable, PREP-16); or when the first no-op run's HEAD isn't the base commit (an
  abbreviated base of ≥ 7 characters matches, case-insensitively). A tool the verifier needs isn't checked: without
  it gold fails (ACC-6).

### Grading

- **ACC-6** Gold passes: 4 runs, the verifier as the task defines it, must all reward 1.0, else `drop`: a broken
  gold leaves the task unsolvable, a flaky one makes the reward of a correct fix chance. Runs share the machine as
  research runs do (ACC-27), so a test that fails under load makes gold flaky.
- **ACC-7** No-op fails: 4 runs that change no code must all reward below 1.0; 1.0 in any → `drop`: graded tests
  that pass without a fix, even by chance, pass a wrong fix too. Each patch adds one empty file, staged with
  `git add -f` (an empty patch gets 0.0 on Live without tests running, SBL-7). First each prints the repo's HEAD; the
  first run's HEAD is ACC-5's.

## Limitations

Not checked:

- Task quality: underspecified instructions, names only the fix defines, weak tests (a partial fix passes), brittle
  tests (a valid fix unlike gold fails), graded tests unrelated to the fix.
- Tests the offline agent can't run because they need the network: the verifier grades as the task defines it.
- A task graded by tests in another language although its gold patch changes a JS/TS file: telling such a test from
  a data fixture needs a list of languages, which no benchmark's own data gives.
- Test ids holding a run-time value (a duration, a date): caught only when they make gold fail.
- Truncated ids (`…`): found while the reporter cuts alike; a changed cut shows as gold failing, and two tests cut
  alike are graded as one.
- Date-dependent tests breaking after acceptance; agent tests named like graded ones (SBL-7).

## Scenarios

- **Gold flaky** (ACC-3, 6): rewards 1.0, 1.0, 0.0 → `drop`, naming the flaky gold.
- **Gold broken** (ACC-3, 6): 0.0 in the first run → `drop`.
- **No-op passes** (ACC-3, 7): first no-op 1.0 → `drop`; `excluded.json` gains it with `No-op passes (ACC-7)`, other
  entries kept.
- **Pull fails** (ACC-3, 5): pull fails → `drop` with `Image unavailable (ACC-5)`; no trial runs.
- **No-op flaky** (ACC-7, 28): no-op rewards 0.0, 0.0, 1.0 → `drop`; the fourth no-op run doesn't run.
- **Wrong HEAD** (ACC-5, 28): the first no-op run's HEAD is another commit → `drop`, naming both; no further runs.
- **Abbreviated base** (ACC-5): base = first 7 characters of HEAD → not flagged; 6 characters, or 7 not matching →
  `drop`.
- **Static drop** (ACC-4, 11, 28, 33): embedded media and a gold patch without a JS/TS file → `drop` with both
  reasons; no pull, no trial.
- **Media in code** (ACC-11): an image only inside Markdown code → not flagged; outside it → `drop`.
- **Language scope** (ACC-33): a gold patch of Markdown and Python only → `drop`; a C addon beside a JS fix → not
  flagged.
- **Gate edge cases** (ACC-4–7, 11, 30, 33): per gate, a variant of each pattern it must catch → flagged; a
  lookalike → not.
