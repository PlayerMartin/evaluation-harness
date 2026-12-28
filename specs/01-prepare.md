# 01 Prepare

Turn an upstream benchmark into a local Harbor dataset, once. Filtering, conversion and hardening happen here only;
runs never change tasks. Any prepared task dir shows exactly what the agent and verifier get.

## Requirements

- **PREP-1** One adapter per benchmark; each adapter produces one dataset, named after the benchmark. Exception: a
  derived dataset (PREP-18) copies tasks from prepared datasets instead of an upstream benchmark.
- **PREP-2** The upstream source MUST be pinned to an exact revision (commit, dataset revision), never a moving ref.
  A derived dataset is pinned by its sources' pins and its fixed task list.
- **PREP-3** The adapter selects the tasks to keep and writes one Harbor task dir per kept task.
- **PREP-4** Each task has an `id` (its task dir name) and a `stratum` (Glossary; used by SPLIT-2).
- **PREP-5** The adapter declares the expected task count after filtering; `prepare` MUST fail on any other count.
- **PREP-6** The adapter MUST fail on upstream data of unexpected shape, and MUST NOT leave a partial dataset.
- **PREP-7** Output layout:

  ```
  datasets/<benchmark>/
    tasks/<task-id>/    Harbor task dirs
    index.jsonl         one {"id", "stratum"} per task, sorted by id
    split.json          02-split.md
    excluded.json       PREP-17
  ```

- **PREP-8** Every task dir MUST be a valid Harbor task as written, needing no change at run time.
- **PREP-9** Deterministic: the same adapter and pin produce identical `tasks/` and `index.jsonl`.
- **PREP-10** Re-running `prepare` replaces `tasks/` and `index.jsonl` completely. All checks (PREP-5, PREP-6,
  SPLIT-7) run before anything is written, so a failed `prepare` leaves the old dataset untouched.
- **PREP-11** `prepare` creates `split.json` only if it doesn't exist (SPLIT-6).
- **PREP-12** `prepare` MUST NOT pull or build task images.
- **PREP-13** `index.jsonl`, `split.json` and `excluded.json` are versioned with the project;
  `tasks/` is not (regenerable, PREP-9).
- **PREP-14** `prepare` then builds the pinned Pi (AGENT-2), unless that version is already built.
- **PREP-15** The dataset is byte-identical on Linux and Windows: task files keep upstream's line endings (LF),
  whatever the host's git `core.autocrlf`, and files `prepare` writes use LF. Task files run in Linux containers,
  where a CRLF test patch doesn't apply.
- **PREP-16** No newer history: no agent ever sees a commit newer than its task's base. Every adapter's
  `[environment.healthcheck]` runs the shared start checks (`evalharness/benchmarks/shared.py`) in the agent's
  container, before agent setup and before it records any commit newer than the base (e.g. `refs/start`):
  - `git rev-list --all --not <base> --count` must be 0, base = the task's base commit.
  - A failing check fails the healthcheck, so the trial ends before agent setup (EXEC-6).
  - Why in the container and not only in an image check: Harbor may run another image than the one built from
    the task's Dockerfile (facts/harbor.md).
  - Any further check every benchmark needs goes into the same shared start checks.
- **PREP-17** Exclusions: `datasets/<benchmark>/excluded.json` lists every task the adapter builds but the dataset
  leaves out, each with its reason, keys sorted: `{"<task-id>": "<reason>"}`. Adapters filter only by the upstream
  label (e.g. language); single tasks are dropped here, by acceptance (ACC-3), which adds its drops itself
  (ACC-15). An entry added by hand names the run that showed an acceptance gate failing (e.g. gold failing in an
  earlier run); one for a hanging verifier names only the rule (SPLIT-11). `prepare` never writes it.
  - `prepare` leaves excluded tasks out of `tasks/` and `index.jsonl`. PREP-5's expected count is that of the
    dataset after the exclusions, so a new exclusion also lowers the adapter's expected count.
  - An excluded id the adapter doesn't produce fails `prepare`, naming it (a stale exclusion).
  - No file: nothing is excluded.
- **PREP-18** A derived dataset is a fixed list of dev tasks of prepared datasets. Adding one takes two changes: its
  task list in `evalharness/benchmarks/sanity/datasets.py`, and its spec `benchmarks/sanity/<name>.md` with its
  purpose, how the tasks were chosen, and the list. Every derived dataset follows DSN-1 and DSN-4 to DSN-6 with its own
  name and list, and its expected count (PREP-5) is the length of the list; its spec doesn't repeat these rules.

## Scenarios

- **Fresh** (PREP-5, 7, 11): no dataset → `prepare` → `tasks/`, `index.jsonl`, `split.json` exist; index has the
  expected count.
- **Re-prepare** (PREP-9, 10, 11): prepared dataset → `prepare` again → `tasks/` and `index.jsonl` byte-identical,
  `split.json` untouched.
- **Shape change** (PREP-6): an upstream task the adapter doesn't expect → `prepare` fails naming the task; no
  dataset written.
- **Wrong count** (PREP-5): filter keeps a different number → `prepare` fails reporting expected and actual.
- **History checked at start** (PREP-16): every adapter's prepared task → its healthcheck runs the shared start
  checks against its base, before it records anything newer than the base.
- **Excluded** (PREP-17): the adapter builds the expected count plus 2 tasks, `excluded.json` names those 2 →
  `prepare` → neither is in `tasks/` or `index.jsonl`; the index has the expected count.
- **Exclusion not counted** (PREP-5, PREP-17): `excluded.json` names a task but the expected count still includes it
  → `prepare` fails reporting expected, kept and excluded counts.
- **Stale exclusion** (PREP-17): `excluded.json` names an id the adapter doesn't produce → `prepare` fails naming
  it; no dataset written.
- **Derived** (PREP-18): fake sources holding the listed tasks plus others → `prepare` of any derived dataset → exactly
  its listed tasks, each dir identical to its source's, strata = source names, all in `dev`.
- **Windows checkout** (PREP-15): host git with `core.autocrlf=true` → no task file contains CRLF.
