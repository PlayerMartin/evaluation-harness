# Adapter: SWE-bench Pro V2 (JavaScript / TypeScript)

The JS/TS tasks of SWE-bench Pro V2, graded so the agent cannot influence its own grading.

## Requirements

- **SBP-1** Dataset name `swe-bench-pro-v2`. Source: `https://github.com/scaleapi/SWE-bench_Pro-os` @
  `66f92766bba642462d4bbe5479e83f91f9211862`, `v2/tasks/`: 642 tasks already in Harbor format,
  each referencing a prebuilt task image.
- **SBP-2** Keep only JS/TS repos. The repo comes from the task id (`instance_<org>__<repo>-<sha>…`):

  | Repo | Language | Tasks | Dev | Eval |
  |---|---|---|---|---|
  | NodeBB/NodeBB | JavaScript | 38 | 11 | 27 |
  | protonmail/webclients | TypeScript | 55 | 17 | 38 |
  | element-hq/element-web | TypeScript | 52 | 16 | 36 |
  | tutao/tutanota | TypeScript | 4 | 1 | 3 |
  | **Total** | | **149** | **45** | **104** |

- **SBP-3** Expected task count: 149 (PREP-5).
- **SBP-4** A task id not matching `instance_<org>__<repo>-<sha>…` fails `prepare` (PREP-6); other repos are
  filtered out.
- **SBP-5** Before agent setup, an `[environment.healthcheck]` records the repo's `HEAD` as `refs/base`
  (`git update-ref refs/base HEAD`); upstream data can't supply it (the task id's sha isn't in the image's repo).
  It also adds every file untracked at that point to `.git/info/exclude` (anchored paths): images ship such files
  (NodeBB: Redis data in `appendonlydir/`), and the fresh verifier container has them too. It sets a repo-local
  git identity (`user.name` `agent`, `user.email` `agent@localhost`): no image has one, so `git commit` would fail.
  After the agent phase, a `[[verifier.collect]]` hook collects all of the agent's changes against `refs/base`
  (commits, new files and binaries included; git-ignored and excluded files left out) as one patch into the
  attempt's artifacts. The agent can see and change `refs/base`, the exclude list and the identity; that only
  spoils its own patch.
- **SBP-6** The verifier runs in a fresh container from the task image, applies the patch as upstream's
  `v2/tooling/patch_replay.py` does (`git apply`, else `git apply --3way`, else `patch --fuzz=3`; a missing or
  empty patch applies nothing, also when the collect hook failed), then runs the upstream test script unchanged.
  Nothing from the agent's container but the patch reaches the verifier. The upstream script resets test code
  files to base (by path: `test/`, `tests/`, `__tests__/`, `spec/`, `*.test.*`, `*.spec.*`, …) and applies the
  benchmark's test patch. Fixtures, mocks, snapshots and test-runner config are not reset: a known gap, accepted
  for the baseline; hardening comes only if trajectories show it exploited. A patch that fails to apply gives
  reward 0.0 (`failed`).
- **SBP-7** Only kept (JS/TS) tasks are transformed or checked beyond SBP-4. The transform expects each to have
  `[verifier] collect = []` (or none), no `[verifier] environment_mode` and no `[environment.healthcheck]`; any
  other task fails `prepare` (PREP-6).
- **SBP-8** Beyond SBP-5–7 nothing in a task changes: instruction, image, timeouts, resources, network policy.
  (Upstream agent phases have no network, so with AGENT-13 the agent reaches only the model endpoint.)
- **SBP-9** Stratum = repo (`org/repo`). With SPLIT-4 defaults the split is the Dev/Eval columns of SBP-2.

## Acceptance (before research use)

- **Valid** (PREP-8): Harbor's task linter reports no problems on any task.
- **Gold passes** (SBP-5, 6): Harbor's oracle agent (applies the reference solution) → reward 1.0 on all 149.
- **No-op fails** (SBP-6): an agent that changes nothing → reward 0.0 on a sample.
- **Commits kept** (SBP-5): agent commits the gold patch, then edits nothing → reward 1.0.
- **Tampering useless** (SBP-6): agent edits or deletes test code files without fixing the bug → reward 0.0.
- **Bad patch** (SBP-6): a patch that doesn't apply → reward 0.0.
