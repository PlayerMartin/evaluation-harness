# Adapter: SWE-gen-JS (TypeScript / JavaScript)

The TS/JS tasks of SWE-gen-JS, graded so the agent cannot influence its own grading. Upstream is in Harbor format
but builds every image from a Dockerfile without git history, grades in the agent's own container and gives the
agent network; the adapter adds a git baseline for collecting the patch and hardens grading and network as SRB does.

## Requirements

- **SGJ-1** Dataset name `swe-gen-js`. Source: `https://github.com/abundant-ai/SWE-gen-JS` @
  `2b265a0b6cbd552252c7ba325346e70065ddfd22`, `tasks/`: 1,000 tasks in Harbor format, each building its image from
  `environment/Dockerfile`. Harbor's legacy registry entry `swe-gen-js@1.0` points every task at this repo and
  commit; `harbor datasets download` fails on Windows (a path in `vercel__turborepo-6279` is too long for git without
  `core.longpaths`), so the adapter fetches the commit with git (`core.longpaths=true`, `core.autocrlf=false`). The
  URL and commit are parameters, so tests need no network.
- **SGJ-2** Keep a task only if all hold, in this order:
  1. its language, the first of `[metadata] tags` (SWE-gen asks the LLM for `[language, tier, framework]`), is
     `typescript` or `javascript` (drops 110: Rust 104, Python 4, Go 2);
  2. its gold patch `solution/fix.patch` changes a TS/JS file (`.ts .tsx .mts .cts .js .jsx .mjs .cjs .vue
     .svelte`), as DSW-2 (drops 22 whose fix is only Lua, Jison, Flow, Rust, GraphQL, docs or dependencies);
  3. it is not one of the two broken tasks whose Dockerfile never applies `bug.patch`, so the image already holds
     the fix: `sindresorhus__execa-752`, `typestrong__ts-node-1155`;
  4. its gold patch changes no lockfile (`yarn.lock`, `package-lock.json`, `pnpm-lock.yaml`,
     `npm-shrinkwrap.json`): the image's dependencies match the base lockfile and the agent has no network to change
     them (SGJ-8), so such a fix is likely unreachable (drops 100).

  | Language | Tasks | Dev | Eval |
  |---|---|---|---|
  | TypeScript | 408 | 122 | 286 |
  | JavaScript | 358 | 107 | 251 |
  | **Total** | **766** | **229** | **537** |

  Upstream's `tasks/release_skip_list.txt` (555 ids, 85 of them in the dataset) is not used: SWE-gen's `--skip-list`
  is an input that skips PRs during generation, not a quality filter.
- **SGJ-3** Expected task count: 766 (PREP-5).
- **SGJ-4** Task id = the task dir name (e.g. `prettier__prettier-15487`). A task without a non-empty `[metadata]
  tags` list fails `prepare` (PREP-6); tasks in other languages are filtered out.
- **SGJ-5** Collect: the images hold the repo in their working directory (`/app/src`, or `/app/bluebird` for
  bluebird; upstream's `test.sh` and Pi start there) without `.git` (the Dockerfile deletes it). Before agent setup
  an `[environment.healthcheck]` (timeout 300 s) checks that the working directory holds `package.json` and no
  `.git`, then makes it a git repo whose one commit holds every file not git-ignored, records that commit as
  `refs/base` and sets a repo-local git identity (`user.name` `agent`, `user.email` `agent@localhost`). A second
  run of the check fails (`.git` exists), so a timed-out or repeated healthcheck fails the trial. After the agent
  phase one `[[verifier.collect]]` hook (timeout 300 s) writes all of the agent's changes against `refs/base`
  (commits, new files and binaries included; git-ignored files left out) to `/logs/artifacts/model.patch`. The agent
  can move `refs/base` or rewrite the history; that only spoils its own patch.
- **SGJ-6** The verifier runs in a fresh container from the task image (`[verifier] environment_mode = "separate"`),
  without `.git`, as upstream's. Nothing from the agent's container but the patch reaches it. The adapter's
  `tests/test.sh` checks that it starts in a directory holding `package.json` (else no reward: EXEC-6), applies the
  patch with `git apply` (a missing or empty patch applies nothing; a patch that fails to apply gives reward 0.0),
  then runs upstream's script, kept as `tests/upstream_test.sh`, unchanged: it reinstalls and rebuilds as upstream
  does, copies the PR's test files from `/tests` over the repo's, runs them and writes reward 1.0 if they pass.
  Upstream graded the agent's live container, where git-ignored changes (e.g. in `node_modules` or `dist`) also
  counted; here they don't. Accepted: the agent has no network to install anything (SGJ-8), and only source changes
  are the task. Test files outside the PR's are not reset, so an agent could change test helpers or config: a known
  gap, reproduced unchanged (D29).
- **SGJ-7** Every kept task is checked before any transform; any other shape fails `prepare` (PREP-6): `version`
  `"1.0"` and no `schema_version`, `[verifier]` holding only `timeout_sec` and `env`, no `[agent] network_mode`, no
  `[environment.healthcheck]`, `[environment] allow_internet = true`, and `environment/Dockerfile`,
  `tests/test.sh` and `solution/fix.patch` present.
- **SGJ-8** Network: upstream's agent inherits the environment's `allow_internet = true` (public); the adapter sets
  `[agent] network_mode = "no-network"` (with AGENT-13 the agent reaches only the model endpoint; the fix is a
  public merged PR, D32). The verifier stays public as upstream's (its container copies the task's
  `[environment]`; upstream's `test.sh` reinstalls dependencies). The agent timeout is 5400 s as DeepSWE (DSW-8;
  upstream's 600 s would end trials by wall-clock time, while the turn limit is the real budget, D33, D57). Beyond
  SGJ-5–8 nothing changes: instruction, Dockerfile, the other timeouts (verifier and image build 600 s), resources
  (1 CPU, 10240 MB storage; 2048 MB memory, 4096 MB in 3 tasks), the legacy `version = "1.0"` and `allow_internet`
  fields.
- **SGJ-9** Stratum = language (`typescript`, `javascript`). With SPLIT-4 defaults the split is the Dev/Eval
  columns of SGJ-2.

## Scenarios

- **Fresh** (SGJ-1..4, 9): fake upstream repo with kept tasks and tasks dropped by each rule of SGJ-2 →
  `prepare` → only the kept tasks, split by language.
- **Transform** (SGJ-5, 6, 8): kept task → healthcheck and collect added, verifier separate, agent `no-network`
  with a 5400 s timeout, `test.sh` replaced by the wrapper and upstream's kept as `upstream_test.sh`; everything
  else as upstream.
- **Shape change** (SGJ-7): a kept task with `[verifier] environment_mode` → `prepare` fails naming it.
- **No tags** (SGJ-4): a task without `[metadata] tags` → `prepare` fails naming it.
- **Wrong count** (SGJ-3): one kept task more → `prepare` fails reporting expected and actual.
- **Fetch fails** (SGJ-1): the pinned commit is unreachable → `prepare` fails naming it; no dataset written.

## Acceptance (before research use)

- **Valid** (PREP-8): Harbor's task linter reports no problems on any task.
- **Images build** (SGJ-1): every image builds within its build timeout (each build clones the repo and installs
  dependencies from the network, so registry drift can break it; a failure is investigated, and the task dropped if
  it is upstream's).
- **Gold passes** (SGJ-5, 6): Harbor's oracle agent (applies `fix.patch` with `patch`, uncommitted) → reward 1.0 on
  all 766. This also proves uncommitted changes reach the verifier.
- **No-op fails** (SGJ-6): an agent that changes nothing → reward 0.0 on a sample.
- **Commits kept** (SGJ-5): agent commits the gold patch, then edits nothing → reward 1.0.
- **Baseline fast** (SGJ-5): the healthcheck finishes well within 300 s on the largest repos (nx, turborepo,
  prettier).
