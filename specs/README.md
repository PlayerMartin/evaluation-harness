# EvalHarness specification

EvalHarness measures a Pi coding agent configuration on a benchmark. It runs each task in Harbor and records, per
trial, whether the task was solved and how many tokens and turns it took. It serves harness engineering: iterate
on the **dev** split, run the final harness once on the **eval** split.

## Files

| File | Capability | Prefix |
|---|---|---|
| [01-prepare.md](01-prepare.md) | Upstream benchmark → local Harbor dataset | `PREP` |
| [02-split.md](02-split.md) | Fixed dev/eval split | `SPLIT` |
| [03-run-setup.md](03-run-setup.md) | The file describing an experiment | `SETUP` |
| [04-pi-agent.md](04-pi-agent.md) | Pi inside a Harbor trial | `AGENT` |
| [05-execution.md](05-execution.md) | Outcomes, resume, interruption | `EXEC` |
| [06-results.md](06-results.md) | Trial records and summary | `RES` |
| [07-acceptance.md](07-acceptance.md) | Which tasks of a dataset are fit for research use | `ACC` |
| [08-acceptance-gates.md](08-acceptance-gates.md) | The checks acceptance runs on each task | `ACC` |
| [09-scheduler.md](09-scheduler.md) | One queue for runs and local commands (draft) | `SCHED` |
| [benchmarks/deepswe.md](benchmarks/deepswe.md) | DeepSWE 1.1 TS/JS adapter (held-out) | `DSW` |
| [benchmarks/swe-bench-live-multilang.md](benchmarks/swe-bench-live-multilang.md) | SWE-bench-Live MultiLang TS/JS adapter | `SBL` |
| [benchmarks/swe-rebench-07-2026.md](benchmarks/swe-rebench-07-2026.md) | SWE-rebench 07-2026 TypeScript adapter | `SRB` |
| [benchmarks/sanity/dev-sanity.md](benchmarks/sanity/dev-sanity.md) | Fixed dev subset of DeepSWE, SWE-rebench and Live | `DSN` |
| [benchmarks/sanity/goal-evaluator-sanity.md](benchmarks/sanity/goal-evaluator-sanity.md) | Dev tasks the DeepSeek baseline fails or solves only sometimes | `GES` |
| [benchmarks/sanity/extension-sanity.md](benchmarks/sanity/extension-sanity.md) | Four quick dev tasks to check that an extension works | `EXT` |
| [benchmarks/sanity/hidden-tests-sanity.md](benchmarks/sanity/hidden-tests-sanity.md) | Six dev tasks to try hidden tests on (draft) | `HTS` |
| [features/plan-mode.md](features/plan-mode.md) | Feature: planning phase before the implementation | `PLAN` |
| [features/goal-evaluator.md](features/goal-evaluator.md) | Feature: a second session judges the finished work | `GOAL` |
| [features/static-checks.md](features/static-checks.md) | Feature: type check and lint of changed files after each turn (draft) | `CHECK` |
| [features/hidden-tests.md](features/hidden-tests.md) | Feature: tests written before the run, hidden from the agent (draft) | `HIDE` |
| [facts/](facts/) | Verified behaviour of Harbor, Docker, Pi and the cerit endpoint | — |

## Conventions

- MUST / MUST NOT / SHOULD / MAY as in RFC 2119.
- Requirement IDs are stable: never reused or renumbered. A dropped requirement is marked *Removed*. If its text was never committed, delete it outright instead; the same goes for a spec file that was never committed.
- Each harness feature under test has its own file in `features/` with its own prefix: a built-in extension that a setup
  uses by listing it in `agent.extensions` (default: off).
  One that needs preparation also has a key (SETUP-11). `04-pi-agent.md` holds only what every run shares.
- Scenarios read *given → when → then* and cite the requirements they verify.
- A behaviour change starts as a change to these files.

## Interface

```
evalharness prepare <benchmark>     build datasets/<benchmark>/ and the pinned Pi image evalharness-pi:<version>
evalharness run <setup.yaml>        new run in runs/<name>-<YYYYMMDD-HHMMSS>/
evalharness run <run-dir>           resume that run
evalharness regrade <run-dir>       regrade its trials without outcome.json (--concurrency N)
evalharness accept <benchmark>      acceptance run in runs/acceptance-<benchmark>-<YYYYMMDD-HHMMSS>/ (--concurrency N)
evalharness accept --resume <dir>   resume that acceptance run
```

Extensions add their own commands ([features/](features/)). Commands run from the project folder; `datasets/`, `runs/`, `.cache/` and `.env` are relative to it.

## Glossary

| Term | Meaning |
|---|---|
| Adapter | Benchmark-specific filter + conversion of upstream tasks into Harbor task dirs |
| Dataset | Output of `prepare`: task dirs, task index, split |
| Stratum | Key a task is grouped by for splitting (e.g. repo) |
| Run setup | One YAML file that fully describes an experiment |
| Run | One execution of a run setup, in its own run dir |
| Trial | One task × one repetition |
| Attempt | One try at a trial = one Harbor trial. More than one only after a cancelled attempt |
| Reward | Harbor verifier's score: 1.0 solved, 0.0 not solved |

## Non-goals

- Statistics or analysis (pass@k, means, CIs, run comparison). A separate phase reads the trial records.
- Grading outside the Harbor verifier. Non-binary rewards.
- LLM judging of trajectories.
- Dry runs. Runs over hand-picked tasks: a run always covers a whole split.
- Image prefetching or cleanup.
- Per-run Pi version, Pi from source, Pi files beyond AGENT-3, per-run extension options.
- MCP. Execution anywhere but local Docker. Cross-process endpoint rate limiting.
- Automatic retries. Stopping by any signal but Ctrl-C (closing the terminal leaves Harbor's containers running).
- Two invocations on the same run dir at once.
