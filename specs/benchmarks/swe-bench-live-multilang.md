# Adapter: SWE-bench-Live MultiLang (TypeScript / JavaScript)

The TS and JS splits of SWE-bench-Live MultiLang, converted into Harbor tasks and graded as upstream grades them,
in a separate verifier so the agent cannot influence its own grading. Upstream is not in Harbor format: the adapter
writes every task dir from one dataset row.

## Requirements

- **SBL-1** Dataset name `swe-bench-live-multilang`. Sources, all pinned (PREP-2):
  - Data: Hugging Face dataset `SWE-bench-Live/MultiLang` @ revision
    `b0c7fbf2a4b5c67823518c9a249cbdc4d61d67f2`, files `data/ts-00000-of-00001.parquet` (111 rows) and
    `data/js-00000-of-00001.parquet` (108 rows), downloaded from
    `https://huggingface.co/datasets/SWE-bench-Live/MultiLang/resolve/<revision>/<file>` and read with `pyarrow`.
    The base URL is a parameter, so tests need no network.
  - Grading reproduced from `microsoft/SWE-bench-Live` @ `f04ca5c17493fea076b3ae0eee7d21916c074bda`
    (`evaluation/evaluation.py`) and its runtime `microsoft/RepoLaunch` @
    `c4b623d930f3728e5338664bb634021b98492cbf` (`launch/core/platforms/linux.py`, `launch/scripts/parser.py`).
- **SBL-2** Keep every row of both files, except:
  - 8 JS rows whose gold patch changes no JS/TS file (JSON, Markdown, Python, Ruby, CSS only):
    `stdlib-js__stdlib-7672`, `MultiQC__MultiQC-3242`, `asciidwango__js-primer-1834`, `asciidwango__js-primer-1837`,
    `simple-icons__simple-icons-13659`, `reactjs__react-rails-1418`, `notionnext-org__NotionNext-4316`,
    `notionnext-org__NotionNext-4338`;
  - 3 JS rows whose `docker_image` does not exist on Docker Hub (manifest request 401, 2026-12-11):
    `Automattic__mongoose-16153`, `proj4js__proj4js-560`, `Mintplex-Labs__anything-llm-5252`;
  - 11 rows whose gold patch scored 0.0 in our verifier (dev acceptance, `runs/archive/acceptance-swe-bench-live-multilang-20261212-032305`):
    `TanStack__router-4751`, `cloudflare__workers-sdk-10032`, `cloudflare__workers-sdk-10209`,
    `excalidraw__excalidraw-9760`, `recharts__recharts-6124`, `remotion-dev__remotion-5529`, `vercel__ai-7326` (TS);
    `facebook__stylex-1209`, `hotwired__turbo-1421`, `open-gsd__gsd-core-2079`, `open-gsd__gsd-core-2233` (JS).
    A 12th, `TanStack__router-4978`, is kept: it failed only without a terminal, and its gold scored 1.0 twice under
    SBL-7's (`runs/archive/live-verifier-tty-20261213-113850`, `runs/archive/live-verifier-tty-20261215-225312`);
  - 1 JS row whose F2P id holds a test duration, so it recurs only by chance (`FileSystem :: #writeFile :: set
    lastModified (102ms)`; dev re-acceptance, `runs/archive/acceptance-swe-bench-live-multilang-20261213-142240`):
    `camunda__camunda-modeler-5121`;
  - 1 TS row whose gold patch scored 0.0 and 1.0 in two clean runs of the repeated gold check (D80,
    `runs/acceptance-swe-bench-live-multilang-20261215-070644`): `formbricks__formbricks-6302`;
  - 2 rows whose gold patch scored 0.0 again in a gold check alone on an idle machine, because the expected tests
    never report (`runs/acceptance-swe-bench-live-multilang-20261216-151236`): `taiga-family__taiga-ui-11501` (TS;
    221 of 265 F2P ids missing, they depend on interleaved nx output), `stdlib-js__stdlib-5914` (JS; an unrelated
    failing test stops `make test` before `@stdlib/plot` and `@stdlib/string`, which hold every expected test);
  - 4 TS rows whose gold check hit the 3000 s verifier timeout (SBL-8) in the same run, alone on an idle machine:
    `TanStack__router-4629`, `better-auth__better-auth-4175`, `maplibre__maplibre-gl-js-6216`,
    `puppeteer__puppeteer-14826`.

  | Split | Rows | Kept | Dev | Eval |
  |---|---|---|---|---|
  | `ts` | 111 | 98 | 20 | 78 |
  | `js` | 108 | 91 | 23 | 68 |
  | **Total** | **219** | **189** | **43** | **146** |

- **SBL-3** Expected task count: 189 (PREP-5).
- **SBL-4** Task id = `instance_id` (e.g. `owid__owid-grapher-5115`). Every row of both files is checked before
  anything is written; any other shape fails `prepare` (PREP-6), naming the row: the columns `instance_id`,
  `base_commit`, `docker_image`, `problem_statement`, `patch`, `test_patch`, `log_parser` are strings and
  `rebuild_cmds`, `test_cmds`, `print_cmds`, `FAIL_TO_PASS`, `PASS_TO_PASS` lists of strings; `instance_id` matches
  `[A-Za-z0-9][A-Za-z0-9._-]*` and is unique; `base_commit` is 40 lowercase hex digits; `docker_image`,
  `problem_statement`, `patch`, `test_patch`, `test_cmds`, `print_cmds` and `FAIL_TO_PASS` are non-empty; `log_parser`
  defines `def parser(`. Upstream's `"pytest"` parser shorthand and empty `print_cmds` (both Python-only legacy) are
  therefore rejected.
- **SBL-5** Each task dir, written from its row (other columns are not used; text written byte-exact as UTF-8, LF as
  upstream, PREP-15):

  | File | Content |
  |---|---|
  | `instruction.md` | `problem_statement`, unchanged (the protocol gives the agent nothing else) |
  | `environment/Dockerfile` | `FROM <docker_image>`, then one `RUN` that strips history (SBL-10) |
  | `task.toml` | SBL-6–8 |
  | `solution/solution.patch`, `solution/solve.sh` | gold `patch`; `solve.sh` applies it in `/testbed` with `git apply`, uncommitted (oracle) |
  | `tests/test.patch` | `test_patch` |
  | `tests/parser.py` | `log_parser`, unchanged |
  | `tests/run_tests.sh` | the joined commands (SBL-7) |
  | `tests/config.json` | `{"instance_id", "log", "FAIL_TO_PASS", "PASS_TO_PASS"}`; `log` is the log path of SBL-7 |
  | `tests/test.sh`, `tests/apply.sh`, `tests/grade.py` | shared by all tasks, kept in the adapter package |

- **SBL-6** Collect as SRB-5, in `/testbed` (every checked image's workdir): before agent setup an
  `[environment.healthcheck]` (timeout 300 s) first runs the start checks (PREP-16), then adds every file untracked at that point to `.git/info/exclude` (anchored paths), sets a
  repo-local git identity (`user.name` `agent`, `user.email` `agent@localhost`) and records the starting worktree as `refs/start` (`git stash create`, a commit of the tracked files as the image ships them; `HEAD` if they are unchanged); after the agent phase
  one `[[verifier.collect]]` hook (timeout 300 s) writes all of the agent's changes against `refs/start` (commits, new
  files and binaries included; git-ignored and excluded files left out) to `/logs/artifacts/model.patch`. It writes `model.patch.tmp` and renames it to `model.patch` only once `git diff` has finished, so a hook that fails (e.g. `git add` on a leftover `.git/index.lock`) or times out leaves no `model.patch`, never a partial one.
- **SBL-7** Grading reproduces upstream's `run_instance` / `evaluate_instance`, in a fresh container from the task
  image (`[verifier] environment_mode = "separate"`, `tests/` uploaded to `/tests`). Nothing from the agent's
  container but the patch reaches it. `tests/test.sh`:
  1. A missing `model.patch` gives no reward, an EXEC-6 error (the collect hook failed: the agent's changes were
     lost, not absent). A patch that is only whitespace gives reward 0.0 without running anything (upstream counts it
     `empty_patch`, never evaluated).
  2. In `/testbed`, fresh from the image and so in its shipped state, `apply.sh`:
     1. records the shipped state of every path `test.patch` touches, as git lists them (`git apply --numstat -z`
        on the patch and on its reverse, so both names of a rename); absent paths stay absent;
     2. applies `model.patch`;
     3. puts every such path back to its shipped state, deleting it where the image has none;
     4. applies `test.patch`.

     Both patches with `git apply --reject --whitespace=nowarn`; a failed apply is ignored (rejected hunks are
     dropped), as upstream. So the agent's edits to files the test patch touches never reach the graded tests, as in
     SWE-bench, DeepSWE (DSW) and SWE-rebench (SRB); its edits to every other file count. Upstream applies the test
     patch first and the agent's patch on top, so such edits landed in other tests (git applies a hunk at an offset)
     and failed correct fixes, e.g. 10 of 10 on `grommet__grommet-7718`. The shipped state, not `base_commit`: some
     images ship tracked files changed against the base, and the gold check applied the test patch to them. No
     gold patch touches a file its test patch touches (all 189 tasks), so no correct fix loses a change.

     Known limitation, as upstream and SWE-bench: test files the agent creates or edits outside the test patch stay
     and run, since every `run_tests.sh` runs the whole suite. In the 98 tasks whose F2P ids name no file (only
     suite and test name), an agent test with the same name as a graded one reports under the same id, and the
     task's parser decides which result counts (most keep the last, some the first), in the runner's report order.
     That can fail a correct fix, or let an agent's passing copy hide a graded test that fails. Not closed: telling
     test files from source files differs per repo, and a wrong guess would delete part of a fix. Observed 0 times in
     the 430 Live dev-baseline trials (166 new agent test files, none named like a graded test of another file).
  3. Runs `run_tests.sh` as upstream runs its commands: in an interactive bash with a terminal.
     - Command: `script -qec "bash -i /tests/run_tests.sh" /dev/null`. `bash -i` is interactive (reads
       `~/.bashrc`); `script` (util-linux, in every Debian image) gives it a terminal.
     - Why the terminal: tools print differently without one, and upstream's test ids come from terminal output.
       Example, `TanStack__router-4978` (nx), the same test:
       - with a terminal (upstream's id): ` ✓  @tanstack/eslint-plugin-router  src/__tests__/… > …`
       - without: `@tanstack/eslint-plugin-router:  ✓  @tanstack/eslint-plugin-router  src/__tests__/… > …`
       Without a terminal 856 P2P ids had no match and the gold patch scored 0.0; with one, 1.0
       (`runs/archive/live-verifier-tty-20261213-113850`).
     - `run_tests.sh` has 3 lines: `rebuild_cmds`, `test_cmds`, `print_cmds`, each list joined with ` ; ` as
       upstream (e.g. `pnpm install ; pnpm run build`). Exit codes are ignored.
     - The log is only what `print_cmds` prints (stdout and stderr), saved as `/logs/verifier/post_patch_log.txt`;
       e.g. `{ cat test-output.log ; } > /logs/verifier/post_patch_log.txt 2>&1`. The adapter sets this path once
       and passes it to `grade.py` in `config.json`.
     - Accepted differences from upstream:
       - Upstream types each command, and the terminal echoes it, so its log starts with the command line
         (`{ cat test-output.log ; }`). Ours runs them from a file, so the log has no such line.
       - Upstream stops a command after 150 × 60 minutes (in effect never); we have no per-command limit, only
         the verifier timeout of SBL-8 (3000 s).
  4. `grade.py` runs with the image's `python3`. It cleans the log as RepoLaunch reads terminal output (invalid
     UTF-8 dropped, ANSI escape sequences and every `\r` removed), then `exec`s `parser.py` and calls `parser(log)`,
     as RepoLaunch's `run_parser` (a falsy result counts as `{}`). It writes the statuses to
     `/logs/verifier/status.json` and decides *resolved* exactly as `run_instance` (expected test ids resolved as
     `resolve_test_case`, including its truncated legacy ids; status words matched by substring `pass` / `fail`;
     every P2P test needs a result). Reward 1.0 if resolved, else 0.0. A parser that raises gives reward 0.0 with the
     traceback in the verifier output (upstream gets the traceback instead of statuses: unresolved). Without
     `python3` there is no reward: an EXEC-6 error.
- **SBL-8** `task.toml` beyond SBL-6, 7 (schema `1.4`, `[task] name = "swe-bench-live/<instance_id>"`):
  - Resources (agent and verifier): 4 CPUs, 16384 MB memory, upstream's grading limits (RepoLaunch
    `launch/core/platforms/base.py`: `CPU_CORES = 4`, `MEM_LIMIT = "16g"`, applied in `linux.py`
    `_start_container`). No storage limit (upstream sets none).
  - Timeouts: agent 5400 s and image build 1800 s, as DeepSWE (DSW-8); the turn limit is the real agent budget
    (D57). Upstream sets none for the agent.
  - Verifier 3000 s. Upstream has in effect none: 150 × 60 minutes per command. 1800 s was too short, e.g.
    qwen-code-3310's gold took 1971 s, and 10 DeepSeek trials got no reward from it.
  - Network: environment `public`, agent `no-network` (with AGENT-13 the agent reaches only the model endpoint;
    enforces the protocol's ban on future commits and PRs, D32), verifier `public` (`rebuild_cmds` install packages,
    as upstream).
- **SBL-9** Stratum = split (`ts`, `js`). `dev_fraction` 0.3 (SPLIT-4). The split is the one made with seed 0 from the
  208 tasks kept before the 12 gold failures were dropped, with the 11 still dropped, `camunda__camunda-modeler-5121`
  and `formbricks__formbricks-6302` and the 6 tasks of the last gold check (all dev) removed from `split.json` by
  hand (SPLIT-6 keeps it): the Dev/Eval columns of SBL-2. `TanStack__router-4978` was removed with the 12 and put
  back, so it keeps its dev role. A fresh split of the 189 tasks would differ.
- **SBL-10** No future history (DSW-5): RepoLaunch images keep commits newer than `base_commit` (branches, tags and the
  `origin` remote's refs; up to 19,483 commits in the dev acceptance). The Dockerfile's `RUN`, in `/testbed`, removes
  every remote, deletes every ref except the branch `HEAD` points to, deletes `FETCH_HEAD`, `ORIG_HEAD`,
  `MERGE_HEAD` and `CHERRY_PICK_HEAD`, expires every reflog and prunes unreachable objects (`git gc --prune=now`).
  The build fails unless `git rev-list --all --not <base_commit> --count` is then 0. The worktree, `HEAD` and the
  base commit's history are unchanged.
  `task.toml` names no `docker_image`, so Harbor builds this Dockerfile for the agent and the verifier
  (facts/harbor.md). The healthcheck checks the history again in the running container (PREP-16).

## Scenarios

- **Fresh** (SBL-2, 3, 5): fake parquet files with kept and excluded rows → `prepare` → one task dir per kept row,
  with the files of SBL-5; excluded rows absent.
- **History stripped** (SBL-10): kept row → `environment/Dockerfile` is `FROM <docker_image>` plus the `RUN` of
  SBL-10, ending in the check against the row's `base_commit`; `task.toml` names no `docker_image`.
- **Test files reset** (SBL-7): a repo whose shipped test file differs from its commit; an agent patch that edits
  that test file, a source file, a second test file and creates a file the test patch also creates; a test patch
  that edits the first test file, creates the new file and renames the second test file to a non-ASCII name → after
  `apply.sh` the source file has the agent's edit, the first test file is the shipped version plus the test patch,
  the new file is the test patch's, the second test file exists only under its new name, renamed from the shipped
  version.
- **Bad row** (SBL-4): a row with a 7-digit `base_commit` → `prepare` fails naming the row; no dataset written.
- **Resolved** (SBL-7): parser output with every F2P passing and every P2P passing → reward 1.0.
- **P2P missing** (SBL-7): one P2P test without a result → reward 0.0.
- **F2P fails** (SBL-7): one F2P test `fail` → reward 0.0.
- **Truncated id** (SBL-7): expected `test_a[x` and parser key `test_a[x y]` (first word matches) → matched.
- **Parser raises** (SBL-7): → reward 0.0.
- **Log cleaned** (SBL-7): log with ANSI colour codes, `\r\n` line ends and an invalid UTF-8 byte → the parser
  gets plain `\n` text without them.

## Acceptance (before research use)

- **Valid** (PREP-8): Harbor's task linter reports no problems on any task.
- **Gold passes** (SBL-6, 7): Harbor's oracle agent → reward 1.0 on all 208 (network on in the verifier; registry
  drift can break `rebuild_cmds`, so a failure is investigated, and the task dropped if it is upstream's).
- **No-op fails** (SBL-7): an agent that changes nothing → reward 0.0 on a sample.
- **Commits kept** (SBL-6): agent commits the gold patch, then edits nothing → reward 1.0.
- **python3** (SBL-7): `python3 --version` works in every image.
- **Base is HEAD** (SBL-6): in every image, `/testbed` is a git repo and `git rev-parse HEAD` equals `base_commit`.
- **No future history** (SBL-10): in every image built from `environment/Dockerfile`, no commit newer than the base
  is reachable (`git rev-list --all --not <base> --count` = 0). The gold run's healthcheck confirms it in the
  container Harbor actually starts.
- **Pi runs** (AGENT-2): every image is glibc (Debian bookworm on the 200 checked 2026-12-10).
