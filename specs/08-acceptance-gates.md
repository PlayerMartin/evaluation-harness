# 08 Acceptance gates

The checks acceptance (07) runs on every task, and the verdict each gives when it fails (ACC-3). A gate errs toward
flagging: a false flag costs one review, a miss lets a broken task into research. Patterns are broad; an exception is
made only where it can never hide a real problem.

## Requirements

### Environment

- **ACC-4** Valid task files: Harbor's linter, default rules, reports nothing (task format, tests or solution in the
  agent image, installs or downloads while grading, unsafe container settings). A finding is an adapter bug:
  `review`.
- **ACC-5** Image: not pullable in 3 tries → `drop`. In the trials: no commit newer than the base is reachable
  (Harbor's healthcheck, PREP-16), HEAD is the base commit (an abbreviated base of ≥ 7 characters matches,
  case-insensitively), the C library is glibc (AGENT-2). A failed check → `review`. A tool the verifier needs isn't
  checked: without it gold fails (ACC-6).
- **ACC-24** Shipped changes: no tracked file differs from the base commit, lockfiles of npm, Yarn, pnpm and Bun in
  any folder aside (installs rewrite them). A changed file (half-applied stash, pre-edited test, regenerated file)
  is what the agent takes for the repo → `review`, naming the files; the changes without lockfiles are saved to
  `agent/acceptance-shipped.diff` of the no-op trial (none: no file).
- **ACC-25** Named branch: each branch the instruction names (`main`, `master`, `develop`, `trunk` next to "branch",
  "checkout" or "switch", any case; not inside a longer name like `fix-main`) exists in the repo, else `review`.
  DeepSWE's boilerplate "IMPORTANT: Please work on this in a new branch from main and commit everything when you are
  done.", which ends each of its instructions, doesn't count: the task doesn't depend on that branch.

### Grading

- **ACC-6** Gold passes: 4 online runs must all reward 1.0, else `drop` (flaky or broken): gold is the only proof the
  task is solvable. 1 offline run below 1.0 → `review`: the tests need the network the agent lacks (AGENT-13);
  skipped when the verifier is already offline. Runs share the machine as research runs do (ACC-27), so a test that
  fails under load makes gold flaky.
- **ACC-7** No-op fails: a run that changes no code must reward 0.0; 1.0 → `drop`. Its patch adds one empty file, staged
  with `git add -f` (an empty patch gets 0.0 on Live
  without tests running, SBL-7). First it records the probe of the repo for ACC-5, 8,
  24, 25: HEAD, changed tracked files, local branches, C library, which ACC-8 texts it searched and which the source
  holds.
- **ACC-18** Labels, judged in the no-op run as the benchmark's grader judges it; `review`, naming the tests:
  - a P2P test fails: mislabelled or flaky;
  - no failing F2P test is from the test patch (its id holds a title the patch adds or its test file's name): the
    grade rests on no test of the fix. Names the F2P tests passing and those failing. An F2P test passing beside a
    failing test of the fix is harmless: that test still has to pass;
  - no per-test results.
- **ACC-8** Time-dependent ids: a graded id holding a duration (`102ms`, `1.5 s`) or a date (`2026-01-31`) that is
  in neither the test patch nor the base source → `review`: a runtime value changes per run, so the test is never
  found again; `retries after 500ms` from the source is stable. Without a probe (the runs ended earlier), or for a
  text the probe didn't search, the source is unknown: flagged, marked as unchecked, so the drop or review names it.
- **ACC-9** Verifier headroom: the slowest online gold verifier phase ≤ half the task's verifier timeout, else
  `review`: an agent's patch may be slower and trials share the machine.

### Task definition

Read from the task files only; each flag is `review`. A test path is a file in a test folder (`test/`, `__tests__/`,
`spec/`, `e2e/`, fixtures, mocks, snapshots), a test file (`a.test.ts`, `a.spec.js`, `a_test.js`, snapshot, type
test), a file named `test.*`, or a test runner config (Vitest, Jest, Playwright, Karma, Mocha).

- **ACC-10** Hidden interface, a name the agent can only guess:
  - an export the gold patch adds (ES module, TypeScript or CommonJS; > 3 characters; not a default export, not also
    removed), used in the code the test patch adds to any test file, not in the instruction (whole word, any case).
    Use only in comments or test titles doesn't count;
  - a file the gold patch creates and the added test code imports (`import`, `import()`, `require()`), its name not
    in the instruction (`index.*` by its folder's name). A relative import counts when it resolves to the file; an alias or package import (`~/a/b`,
    `@scope/pkg/a/b`) when the rest of its path ends the file's path; a package's root import by its name.
- **ACC-11** Embedded media: the instruction embeds an image or video (Markdown, HTML) or links a media file or a
  GitHub upload, outside Markdown code. The agent reads text offline.
- **ACC-12** Solution in the instruction: ≥ half of the gold patch's added lines longer than 25 characters (trimmed)
  appear verbatim in the instruction.
- **ACC-13** Patch scope: the test patch changes a non-test path, or a file the gold patch also changes.
- **ACC-33** Language scope: the gold or test patch changes source code in another programming language than JS/TS
  (e.g. Python, Go, Rust, Java, C), naming the files. The benchmarks measure JS/TS work; a task graded by or requiring
  another language's code is out of scope. Shell runners, configs, data, styles and docs aren't flagged.
- **ACC-14** Duplicates: another task has the same repo, base commit and F2P set; both flagged, each naming the
  other.
- **ACC-19** New tests not graded: the test patch adds tests or a suite, but no F2P id contains any of their titles
  (escapes decoded, trimmed). Titles built at run time (template, placeholder) can't be checked.
- **ACC-20** Ids defined by the fix: a string in the gold patch's added lines (capital first, ≥ 7 characters) is
  part of an F2P id but in neither the test patch nor the instruction (any case): the agent's own naming decides
  whether the tests are found.
- **ACC-21** Snapshots: the test patch changes a snapshot, `.svg`, `.html` or `.md` file: exact output the
  instruction rarely states.
- **ACC-22** Dependency change: the gold patch changes a lockfile (ACC-24) or a `package.json` dependency to a
  version, range, dist-tag or remote package (npm, git, URL), which the offline agent can't install. Not:
  `workspace:` and `file:` packages, the package's own version, repository, metadata or engines.

## Limitations

Not checked:

- Weak tests: a partial fix can pass, a brittle test can fail a valid fix unlike gold.
- Truncated ids (`…`): found while the reporter cuts alike; a changed cut shows as gold failing, and two tests cut
  alike are graded as one.
- Date-dependent tests breaking after acceptance; agent tests named like graded ones (SBL-7).
- F2P tests unrelated to the fix (failing at the base for another reason): manual review only.

## Scenarios

- **Gold flaky** (ACC-3, 6): online rewards 1.0, 1.0, 0.0, 1.0 → `drop`, naming the flaky gold.
- **Gold broken** (ACC-3, 6): 0.0 in every online run → `drop`.
- **Gold needs network** (ACC-6): online 1.0 four times, offline 0.0 → `review`.
- **No-op passes** (ACC-3, 7): no-op 1.0 → `drop`; `excluded.json` gains it with `No-op passes (ACC-7)`, other
  entries kept.
- **Pull fails** (ACC-3, 5): pull fails → `drop` with `Image unavailable (ACC-5)`; no trial runs.
- **F2P passes without the fix** (ACC-18): → `review`, naming the test.
- **P2P fails without the fix** (ACC-18): fails in the no-op run, passes with gold → `review`.
- **Duration in an id** (ACC-8): P2P `suite > writes a file (102ms)`, `102ms` nowhere in the source → `review`;
  `retries after 500ms` with `500ms` in the test patch → not flagged.
- **Shipped changes** (ACC-24): `test/a.test.js` changed → `review`, naming it, its diff saved without lockfiles;
  only `package-lock.json` and `packages/x/yarn.lock` changed → not flagged.
- **Named branch** (ACC-25): "branch from main", repo has only `master` → `review`; only the boilerplate → not.
- **Abbreviated base** (ACC-5): base = first 7 characters of HEAD → not flagged; 6 characters, or 7 not matching →
  `review`.
- **Static flags** (ACC-10–14, 19–22): each gate's pattern → flagged; a task without it → not.
- **Own version** (ACC-22): a new `package.json` whose only version is its own `0.0.0` → not flagged.
- **Hidden interface in prose** (ACC-10): an export the tests name only in a comment or title → not flagged; a new
  file of a new package the instruction names, imported by the test → flagged.
- **Language scope** (ACC-33): a Python fix graded by a Python test → `review`, naming both; a JS fix with JS
  tests → not flagged.
- **Gate edge cases** (ACC-4–25, 30, 33): per gate, a variant of each pattern it must catch → flagged; a lookalike →
  not.
