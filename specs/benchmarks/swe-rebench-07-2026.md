# Adapter: SWE-rebench 07-2026 (TypeScript)

The TypeScript tasks of the July 2026 SWE-rebench leaderboard snapshot, graded so the agent cannot influence its own
grading. Upstream is in Harbor format but grades in the agent's own container and gives the agent network; the
adapter hardens both.

## Requirements

- **SRB-1** Dataset name `swe-rebench-07-2026`. Source: Harbor package registry dataset
  `ibragim-badertdinov/swe-rebench-07-2026` @
  `sha256:727f5d0a77a15bb4dc30b9919ff47ec0a99a932aab297bea0727537953554d6d` (tag `2026-07-r4`, also `latest` on
  2026-12-11): 111 tasks in Go, Java, Python, Rust and TypeScript, each referencing a prebuilt image pinned by digest.
  Fetched with `harbor datasets download <name>@<digest> --export -o <dir>`; the Harbor command is a parameter
  (default `["harbor"]`), so tests need no network.
- **SRB-2** Keep only tasks whose `tests/config.json` has `"language": "typescript"`: 24 tasks in 15 repos. Every
  kept gold patch changes TS/JS files (checked 2026-12-11), so none is dropped as mislabelled.

  | Language | Tasks | Dev | Eval |
  |---|---|---|---|
  | TypeScript | 24 | 7 | 17 |

- **SRB-3** Expected task count: 24 (PREP-5).
- **SRB-4** Task id = the task dir name as downloaded (e.g. `vuejs__core-14897`). A task without a readable
  `tests/config.json` holding a string `language` fails `prepare` (PREP-6); tasks in other languages are filtered out.
- **SRB-5** Collect in the image's working directory (every TS image's workdir is its repo, e.g. `/vinext`;
  upstream's `test.sh` and Pi also start there): before agent setup an `[environment.healthcheck]` (timeout 300 s) checks
  that the working directory holds `.git`, runs the start checks against `base_commit` (PREP-16), adds every file untracked at that point to `.git/info/exclude` (anchored paths),
  sets a repo-local git identity (`user.name` `agent`, `user.email` `agent@localhost`) and records the starting worktree as `refs/start` (`git stash create`, a commit of the tracked files as the image ships them; `HEAD` if they are unchanged). After the agent
  phase one `[[verifier.collect]]` hook (timeout 300 s) writes all of the agent's changes against `refs/start`
  (commits, new files and binaries included; git-ignored and excluded files left out) to
  `/logs/artifacts/model.patch`. It writes `model.patch.tmp` and renames it to `model.patch` only once `git diff` has finished, so a hook that fails (e.g. `git add` on a leftover `.git/index.lock`) or times out leaves no `model.patch`, never a partial one. The start, not `base_commit`: some images ship tracked files changed against the base (e.g. LibreChat's `package.json`), which the verifier's fresh container has too, so a patch against the base would carry them and fail to apply. The agent can move `refs/start`; that only spoils its own patch.
- **SRB-6** The verifier runs in a fresh container from the task image (`[verifier] environment_mode = "separate"`).
  Nothing from the agent's container but the patch reaches it. The adapter's `tests/test.sh` applies the patch with
  `git apply` (an empty patch applies nothing; a patch that fails to apply gives reward 0.0; a missing `model.patch`
  gives no reward, an EXEC-6 error: the agent's changes were lost, not absent), then runs
  upstream's script, kept as `tests/upstream_test.sh`, unchanged: it resets the test files to `base_commit`, applies
  the test patch, runs the tests, parses the log with SWE-rebench's parser and writes the reward. Upstream graded the
  agent's live container, where untracked and git-ignored changes (e.g. in `node_modules`) also counted; here they
  don't. Accepted: the agent has no network to install anything (SRB-8), and only source changes are the task.
- **SRB-7** Every kept task is checked before any transform; any other shape fails `prepare` (PREP-6):
  `schema_version` `"1.3"`, `[verifier] collect = []`, no `[verifier] environment_mode`, no
  `[environment.healthcheck]`, `environment/Dockerfile` present, `tests/` holding exactly `config.json`,
  `swan_log_parsers.py` and `test.sh`, and a `base_commit` of 40 lowercase hex digits in `tests/config.json`.
- **SRB-8** Network: upstream's agent inherits the environment's `public`; the adapter sets `[agent] network_mode =
  "no-network"` (with AGENT-13 the agent reaches only the model endpoint; the fix is a public merged PR). The
  verifier stays `public` as upstream's: its container copies the task's `[environment]`. The agent timeout is 5400 s
  as DeepSWE (DSW-8; upstream's 3000 s would end trials by wall-clock time, while the turn limit is the real budget).
  Beyond SRB-5–8 nothing changes: instruction (issue plus an `## Interface` section), image, the verifier
  timeout (3000 s), resources (1 CPU, 4096 MB memory, 10240 MB storage), the verifier's `env`.
- **SRB-9** Stratum = language (`typescript`, a single stratum). With SPLIT-4 defaults the split is the Dev/Eval
  columns of SRB-2.

## Scenarios

- **Fresh** (SRB-1..4, 9): fake registry with TS and other-language tasks → `prepare` → 24 TS tasks, split 7 / 17.
- **Transform** (SRB-5, 6, 8): kept task → healthcheck and collect added, verifier separate, agent
  `no-network` with a 5400 s timeout, `test.sh` replaced by the wrapper and upstream's kept as `upstream_test.sh`; everything else as
  upstream.
- **Shape change** (SRB-7): a kept task with `[verifier] environment_mode` → `prepare` fails naming it.
- **No language** (SRB-4): a task without `language` in `tests/config.json` → `prepare` fails naming it.
- **Wrong count** (SRB-3): 25 TS tasks → `prepare` fails reporting expected and actual.

## Acceptance (before research use)

Shared gates in [08-acceptance-gates.md](../08-acceptance-gates.md) (ACC); the facts they read here:

- **SRB-10** Facts for acceptance (ACC-26), from the task dir:
  - Repo dir: the image's workdir (SRB-5); image: the `FROM` of `environment/Dockerfile`.
  - Repo, base commit, F2P, P2P, gold patch and test patch: `tests/config.json` `repo`, `base_commit`,
    `FAIL_TO_PASS`, `PASS_TO_PASS`, `patch`, `test_patch`.
  - Per-test results: upstream's `verifier/report.json`, whose `fail_to_pass` and `pass_to_pass` mark each graded
    test `PASSED` or `NOT_FOUND` (failed or missing).
