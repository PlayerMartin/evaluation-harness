# Adapter: SWE-Bench ProMax v1 (TypeScript)

The TypeScript tasks of SWE-Bench ProMax v1, the set its COLM 2026 paper (arXiv 2608.09802) describes, converted to
Harbor tasks and graded as upstream's evaluation runner does, so the agent cannot influence its own grading. Dataset v2
exists but is not used (only its dataset card describes it).

## Requirements

- **PMX-1** Dataset name `swe-bench-promax`. Source: Hugging Face dataset `swe-bench-promax/SWE-Bench-ProMax` @
  `e661ecbfd2286cd61016ca1a096b17e1d39a7629` (2026-12-11), the v1 files `swe-bench-promax.json` (170 records) and
  `eval.json` (one `eval_script` per `instance_id`), downloaded from `<base>/<revision>/<file>`; the base URL is a
  parameter, so tests need no network.
- **PMX-2** Keep only records with `language` `typescript`: 28 tasks in 2 repos.

  | Repo | Tasks | Dev | Eval |
  |---|---|---|---|
  | angular/angular | 25 | 8 | 17 |
  | ant-design/ant-design | 3 | 1 | 2 |
  | **Total** | **28** | **9** | **19** |

- **PMX-3** Expected task count: 28 (PREP-5).
- **PMX-4** Every kept record is checked before any task is written; any other shape fails `prepare` naming the
  record (PREP-6): `instance_id` matching `[A-Za-z0-9][A-Za-z0-9._-]*` and occurring once, `repo`, non-empty
  `problem_statement` and `patch`, a `base_commit` of 40 lowercase hex digits, `image_name`
  `key4127/refactor-dockerhub:<instance_id>`, `working_dir` `/testbed`, an image digest in the adapter (PMX-6), and
  an `eval.json` entry whose `eval_script` contains `OMNIGRIL_EXIT_CODE`. Records in other languages are not checked.
  Task id = `instance_id`.
- **PMX-5** Each task dir (text written byte-exact as UTF-8, PREP-15):

  | File | Content |
  |---|---|
  | `instruction.md` | `problem_statement`, unchanged (`hints_text` is not given: the paper gives the agent the issue description only) |
  | `environment/Dockerfile` | `FROM <image_name>@<digest>` |
  | `task.toml` | PMX-8 |
  | `solution/solution.patch`, `solution/solve.sh` | gold `patch`; `solve.sh` applies it in `/testbed` as upstream applies a patch, uncommitted (oracle) |
  | `tests/eval.sh` | the record's `eval_script`, unchanged |
  | `tests/test.sh`, `tests/grade.sh` | shared by all tasks, kept in the adapter package |

- **PMX-6** Images are pinned: the adapter holds the Docker Hub digest of each kept tag (read from the Docker Hub API
  2026-12-11; the tags were last pushed 2026-11-22), and `docker_image` is `<image_name>@<digest>`.
- **PMX-7** Collect as SBL-6 in `/testbed`: before agent setup an `[environment.healthcheck]` (timeout 300 s) adds every file
  untracked at that point to `.git/info/exclude` (anchored paths), sets a repo-local git identity (`user.name`
  `agent`, `user.email` `agent@localhost`) and records the starting worktree as `refs/start` (`git stash create`, a commit of the tracked files as the image ships them; `HEAD` if they are unchanged); after the agent phase one `[[verifier.collect]]` hook
  (timeout 300 s) writes all of the agent's changes against `refs/start` (commits, new files and binaries included;
  git-ignored and excluded files left out) to `/logs/artifacts/model.patch`. It writes `model.patch.tmp` and renames it to `model.patch` only once `git diff` has finished, so a hook that fails (e.g. `git add` on a leftover `.git/index.lock`) or times out leaves no `model.patch`, never a partial one.
- **PMX-8** Grading reproduces upstream's `src/evaluation/test_run.py` (`run_single_patch`, `analyze_test_output`) in a
  fresh container from the task image (`[verifier] environment_mode = "separate"`). Nothing from the agent's container
  but the patch reaches it. `tests/test.sh`, in `/testbed` (else no reward: EXEC-6):
  1. A non-empty patch is applied with `git apply -v`, falling back to `patch -p1`, within 60 s. A failed or
     timed-out apply gives reward 0.0 without running the tests (upstream runs them but counts the attempt failed).
     An empty patch applies nothing, and the base is graded. A missing `model.patch` gives no reward, an EXEC-6
     error (the collect hook failed).
  2. Copies `eval.sh` to `/tmp/evaluate.sh` and runs it with `bash` within 2,400 s, stdout and stderr kept apart in
     `/logs/verifier/`. A timeout counts as a failure, as upstream's `TIMEOUT_EVAL`.
  3. `grade.sh` decides as `analyze_test_output`, on stdout, a newline and stderr joined in that order: reward 0.0 if
     `OMNIGRIL_TEST_PATCH_APPLY_FAILED=1` occurs; else, if a line ends with `OMNIGRIL_EXIT_CODE=<n>` (optional
     trailing whitespace; the first such line counts), reward 1.0 only if `n` and the script's exit code are both 0;
     without that line, reward 1.0 only if the exit code is 0.
  4. Not reproduced:
     - the gold-patch run per prediction: it only drops tasks whose gold fails, which the acceptance oracle does;
       its output comparison changes no result (it sets variables the result doesn't read);
     - the flaky-retry patterns (Rust tokio timeout messages);
     - the container hostname and its `/etc/hosts` entries (no TS eval script uses them; a test resolving the
       hostname would show in the oracle check);
     - no swap (`--memory-swap` = memory): Harbor sets only the memory limit, so Docker allows swap on top;
     - `docker exec -u root`: Harbor runs the script as the image's user.
- **PMX-9** `task.toml` (schema `1.4`, `[task] name = "swe-bench-promax/<instance_id>"`, `[metadata]` repo and
  base commit):
  - Resources (agent and verifier): 4 CPUs, 12288 MB memory, upstream's grading caps (`PROMAX_DOCKER_CPUS`,
    `PROMAX_DOCKER_MEMORY`). No storage limit.
  - Verifier `env`: upstream's `DOCKER_ENV` with its parallelism bounds for 4 CPUs (offline package managers,
    `MAKEFLAGS=-j2`, `CMAKE_BUILD_PARALLEL_LEVEL=2`, `CTEST_PARALLEL_LEVEL=2`, `OMP_NUM_THREADS=4`,
    `OPENBLAS_NUM_THREADS=4`, `MKL_NUM_THREADS=4`). The agent gets none of them (upstream sets no agent environment).
  - Timeouts: agent 5400 s as DeepSWE (DSW-8; the turn limit is the real budget, D57); verifier 3000 s (above the
    60 s apply and 2,400 s eval limits of PMX-8, which decide a timeout as upstream); image pull 1800 s.
  - Network: environment, agent and verifier `no-network` (upstream grades with `--network none`; the agent reaches
    only the model endpoint, AGENT-13).
- **PMX-10** Stratum = repo. With SPLIT-4 defaults the split is the Dev/Eval columns of PMX-2.

## Scenarios

- **Fresh** (PMX-1..3, 5, 10): fake v1 files with the 28 TS records and records in other languages → `prepare` →
  28 task dirs with the files of PMX-5, split 9 / 19 by repo.
- **Task toml** (PMX-6, 7, 9): a task's `task.toml` has the pinned image, healthcheck, collect, resources, timeouts,
  network and verifier env of PMX-6–9.
- **Bad record** (PMX-4): a kept record with a 7-digit `base_commit`, another image name, or an eval script without
  the marker → `prepare` fails naming it; no dataset written.
- **Wrong count** (PMX-3): one TS record more → `prepare` fails reporting expected and actual.
- **Download fails** (PMX-1): the files are unreachable → `prepare` fails naming the URL.
- **Graded** (PMX-8): marker 0 and exit 0 → 1; marker 1, or marker 0 with exit 1, → 0; no marker and exit 0 → 1;
  the test-patch-failed marker → 0; a marker only on stderr counts; stdout's marker wins over stderr's.

## Acceptance (before research use)

- **Valid** (PREP-8): Harbor's task linter reports no problems on any task.
- **Images pull** (PMX-6): every pinned digest pulls (2.0–5.3 GB each, Angular 3–5 GB).
- **Gold passes** (PMX-7, 8): Harbor's oracle agent → reward 1.0 on all 28. A failure is investigated; a task whose
  gold patch fails upstream's own runner too is dropped (upstream leaves it out of its pass rate).
- **No-op fails** (PMX-8): an agent that changes nothing → reward 0.0 on a sample.
- **Commits kept** (PMX-7): agent commits the gold patch, then edits nothing → reward 1.0.
- **Root** (PMX-8): every image's user is root, as upstream's `docker exec -u root`.
- **Base is HEAD** (PMX-7): in every image, `/testbed` is a git repo and `git rev-parse HEAD` equals `base_commit`.
- **No future history** (PMX-7): in every image, no commit newer than the base is reachable
  (`git rev-list --all --not <base> --count` = 0).
- **Memory** (PMX-9): the Angular Bazel tests pass within 12 GB while 3 trials run at once on the 14.5 GB Docker VM.
