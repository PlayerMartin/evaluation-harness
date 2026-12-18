# Adapter: DeepSWE 1.1 (TypeScript / JavaScript)

The TS/JS tasks of DeepSWE 1.1, graded so the agent cannot influence its own grading. A held-out benchmark: its
`eval` split is a final measurement only; its `dev` split serves probing and infrastructure checks, never harness
iteration.

## Requirements

- **DSW-1** Dataset name `deepswe`. Source: Harbor package registry dataset `datacurve/deep-swe-1-1` @
  `sha256:5affcd534fd90ac85d202d4c63f8b35ddc942140afdd5d60014a21365440a2f5`: 113 tasks already in Harbor format,
  each referencing a prebuilt task image. Fetched with `harbor datasets download <name>@<digest> --export -o <dir>`;
  the Harbor command is a parameter (default `["harbor"]`), so tests need no network.
- **DSW-2** Keep only tasks whose `[metadata] language` is `typescript` or `javascript`, except:
  - two whose label is wrong (their gold patch changes no TS/JS file): `httpx-deterministic-cookie-store` (Python)
    and `prometheus-transactional-reload-status` (Go);
  - `koota-composite-trait-aspects`, dropped for a verified issue in the task.

  | Language | Tasks | Dev | Eval |
  |---|---|---|---|
  | TypeScript | 32 | 10 | 22 |
  | JavaScript | 5 | 2 | 3 |
  | **Total** | **37** | **12** | **25** |

- **DSW-3** Expected task count: 37 (PREP-5).
- **DSW-4** Task id = the task dir name as downloaded (e.g. `arktype-json-schema-refs-dependencies`). A task without
  `[metadata] language` fails `prepare` (PREP-6); tasks in other languages are filtered out.
- **DSW-5** Upstream's collect hook (`git diff --binary <base> HEAD`) captures only committed changes; Pi doesn't
  commit, so the adapter replaces it. Before agent setup, an `[environment.healthcheck]` (timeout 300 s) runs the start checks against `base_commit_hash` (PREP-16), adds every file untracked
  at that point to `.git/info/exclude` (anchored paths) and sets a repo-local git identity (`user.name` `agent`,
  `user.email` `agent@localhost`). After the agent phase, the single `[[verifier.collect]]` hook writes
  all of the agent's changes against `[metadata] base_commit_hash` (commits, new files and binaries included;
  git-ignored and excluded files left out) as one patch to `/logs/artifacts/model.patch`. It writes `model.patch.tmp` and renames it to `model.patch` only once `git diff` has finished, so a hook that fails (e.g. `git add` on a leftover `.git/index.lock`) or times out leaves no `model.patch`, never a partial one. The base is the fixed
  sha, not a ref, so the agent can't move it; the agent can change the exclude list and the identity, which only
  spoils its own patch. The top-level `artifacts` list is emptied: upstream's `["/logs/artifacts/model.patch"]`
  duplicates Harbor's `/logs/artifacts` convention dir, which already carries the patch to the verifier. Harbor
  records the duplicate as `skipped` in the trial's artifact manifest, and `harbor trials regrade` refuses any trial
  with a skipped entry, so with it no trial could be regraded (EXEC-22).
- **DSW-6** Grading is upstream's, unchanged: the verifier runs in a separate environment built from the task's
  `tests/Dockerfile` (task image plus hidden tests), without network; `tests/grader.py` resets the files the patch
  touches to the base commit, applies `model.patch`, runs the task's suites and writes `reward.json`. Nothing from
  the agent's container but the patch reaches the verifier. One line is added to `tests/test.sh`, right after the
  shebang: a missing `model.patch` exits without a reward, an EXEC-6 error (upstream would grade the base state). An
  empty patch grades the base state; a patch
  that fails to apply gives reward 0.0 (`failed`). Upstream's crash sentinel (`reward.txt` = -1) is an EXEC-6
  error (reward neither 0.0 nor 1.0); the other `reward.json` fields are not interpreted.
- **DSW-7** Every task is checked before any transform; any other shape fails `prepare` (PREP-6): `schema_version`
  `"1.3"`, `[verifier] environment_mode = "separate"`, exactly one `[[verifier.collect]]`, no
  `[environment.healthcheck]`, `artifacts = ["/logs/artifacts/model.patch"]`, a `[metadata] base_commit_hash` of 7–40 lowercase hex digits, and `tests/` holding
  `Dockerfile`, `config.json`, `grader.py`, `test.patch` and `test.sh` (first line `#!/bin/bash`). Short commits are accepted because
  `eicrud-keyset-pagination-cursor` has `68dafce`, which upstream's collect already uses; an ambiguous one makes git
  fail, so the attempt is an error, never a diff against the wrong commit.
- **DSW-8** Beyond DSW-5 (its hooks, the emptied `artifacts`) and DSW-6's added line nothing in a task changes: instruction, images, timeouts (agent 5400 s, verifier 1800 s),
  resources (2 CPUs, 8 GB memory, 20 GB storage), network policy (agent and verifier `no-network`; with AGENT-13 the
  agent reaches only the model endpoint).
- **DSW-9** Stratum = language. The adapter's `dev_fraction` is 0.3 (SPLIT-9); with seed 0 the split is the
  Dev/Eval columns of DSW-2.

## Acceptance (before research use)

- **Valid** (PREP-8): Harbor's task linter reports no problems on any task.
- **Gold passes** (DSW-5, 6): Harbor's oracle agent (applies `solution.patch` without committing) → reward 1.0 on all
  37. This also proves uncommitted changes reach the verifier.
- **No-op fails** (DSW-6): an agent that changes nothing → reward 0.0 on a sample.
- **Commits kept** (DSW-5): agent commits the gold patch, then edits nothing → reward 1.0.
- **Base is HEAD** (DSW-5): in every task image, `git rev-parse HEAD` and `git rev-parse <base_commit_hash>` print
  the same commit.
- **No future history** (DSW-5): in every task image, no commit newer than the base is reachable
  (`git rev-list --all --not <base> --count` = 0), there is no remote and the worktree is clean. Held on the 6 dev
  images (2026-12-09).
