# evalharness

Runs the [Pi](https://github.com/earendil-works/pi-mono) coding agent, with configured extensions,
on benchmarks through [Harbor](https://github.com/harbor-framework/harbor), and grades it with each
benchmark's own method.

Harbor does the heavy lifting: containers, running the agent, verifiers, trajectories.
This project adds benchmark plugins, agent profiles, dev/eval splits and subsets, chunked and
resumable runs, and a single results table.

## Setup

```sh
uv sync
cp .env.example .env                      # add API keys
uv run evalharness runtime build 1.5.2    # Node + Pi for the profiles' pi_version
uv run pytest
```

Run Docker and Harbor inside WSL2 for real runs.

### Pi runtime

Pi isn't installed in each trial. `evalharness runtime build <pi_version>` builds Node 22 and Pi once into
`.cache/pi-runtime/<pi_version>/`, with a `glibc/` and a `musl/` variant (Alpine images). Every trial and judge
container mounts it read-only at `/opt/pi-runtime` and puts the matching `bin/` first on `PATH`, as Harbor's nvm
install would. There's no fallback: a run whose profile `pi_version` has no runtime stops before starting, and a
trial where the mounted runtime doesn't work fails. Build a new runtime when you change `pi_version`.
`evalharness runtime show` lists the built runtimes, and each run records the one it used in `run.json`.

## Concepts

| Thing | Where | What |
|---|---|---|
| Agent profile | `profiles/*.yaml` | model, API-key env var name, Pi version, thinking, extensions |
| Benchmark plugin | `src/evalharness/benchmarks/<name>.py` | turns a benchmark into Harbor tasks |
| Split | `manifests/<bench>/<version>/split.json` | fixed dev/eval split; commit it |
| Run config | `runs/*.yaml` | benchmark × profile × split/subset × repeats |
| Run output | `runs/<run_id>/` | `run.json`, `configs/`, `jobs/chunk-NNN/` (Harbor), `results.jsonl`, `summary.json` |

## Commands

```sh
evalharness benchmarks list
evalharness profile check profiles/example.yaml
evalharness split create <bench> --dev-fraction 0.2 --seed 0
evalharness run runs/example.yaml --dry-run      # writes and validates the Harbor configs
evalharness run runs/example.yaml
evalharness run runs/example.yaml --resume <run_id>
evalharness summary runs/<run_id>
```

## Custom endpoints

Pi doesn't know a custom endpoint's limits. It assumes a 128k context and 16384 output tokens, and a reasoning
model can spend all 16384 on thinking. Such a reply has no tool call, so Pi ends the run. Set the limits and the
thinking cap in the profile by hand. `scripts/probe_endpoint.py <profile>` prints what the endpoint reports
(context size, output limit, proxy defaults, reasoning tokens under a `thinking_token_budget`). For cerit:

```yaml
thinking: high           # Pi caps each reply's thinking at 16384 tokens for high/xhigh/max
thinking_budget: true    # the endpoint (vLLM) honours thinking_token_budget: at the cap the model must answer
context_window: 1048576
max_tokens: 64000        # thinking + answer per reply; Pi fits it into what's left of the context window
```

Pi always sends an output limit: without `max_tokens` it sends 16384. A reply cut off by the output limit is logged
as an error in the trial's `trial.log` and counted in `agent_result.metadata.output_limit_stops`.
`thinking_budget: true` makes Pi send vLLM's `thinking_token_budget` with each request. It needs a thinking level
other than `off`, and only works on endpoints that honour that field. `docs/thinking-budget-report.md` explains why.

## Extensions

One line per extension in the profile:

```yaml
extensions:
  - ./extensions/plan-first/                 # extension folder, e.g. plan-first/plan-first.ts
  - ./extensions/test-runner/                # entries: package.json "pi.extensions" / main / index.ts / top-level files
  - source: ./extensions/budget/             # long form
    env: { BUDGET_USD: "2.00" }
    needs_network: false                      # true = rejected by network-locked benchmarks
```

Every extension is a local folder; a source that points at a single file is rejected.
Entry points are resolved on the host when the profile loads. `ConfiguredPi`
(`src/evalharness/agents/pi.py`) subclasses Harbor's Pi agent. It uploads each extension
to `/opt/evalharness/pi-ext/` (never into the task repo) and passes `--extension <entry>` for each
entry point. Nothing is installed in the container: a directory whose `package.json` lists
`dependencies` must already have them in its `node_modules` (run `npm install --omit=dev` in it),
or the profile is rejected. The profile hash includes extension file contents but skips `node_modules`.

## Benchmarks

### `swebench-pro-v2`

[SWE-bench Pro](https://huggingface.co/datasets/ScaleAI/SWE-bench_Pro) V2: 642 tasks from 11 repos
(Python, Go, JS, TS). Versions: `2.0.0` (all tasks) and `2.0.0-hard` (HARD-51). `prepare` makes a
sparse checkout of the upstream Harbor tasks (`v2/tasks` in
[SWE-bench_Pro-os](https://github.com/scaleapi/SWE-bench_Pro-os)) at a pinned commit, about 63 MB.
Splits are grouped by repo. Example run config: `runs/swebench-pro-v2.yaml`.

Grading follows the upstream protocol:

1. The agent runs without network, except for the model endpoint (Harbor adds the `base_url`
   host to the allowlist). Extensions with `needs_network: true` are rejected.
   `PatchCapturingPi` saves the agent's diff to `agent/model.patch`.
2. `postprocess` applies each patch to a pristine image with Harbor's oracle agent and runs the
   unchanged verifier. Output goes to `runs/<id>/regrade/chunk-NNN/`.

Metrics per trial:
- `reward`: the re-graded score, which is the reported number.
- `reward_in_sandbox`: the verifier result from the agent's own container.
- `regraded`: 1 if the re-grade produced a result.
- `patch_bytes`: size of the captured patch.

An empty patch scores 0. A failed re-grade leaves `reward` unset, so that trial isn't scored.
Task images are several GB each, so use `image_cache: docker`.

### `swe-opt`

[SWE-Opt](https://github.com/SWE-Opt/SWE-Opt): 102 performance-optimization tasks (79 pandas, 12 xarray,
11 scikit-learn). Version `1.0.0` pins the harness commit and the
[dataset](https://huggingface.co/datasets/SWE-Opt/SWE-Opt) revision. `prepare` checks out the harness, runs
`uv sync --locked` in it (its own Python 3.11 environment, so `uv` must be on `PATH`), exports the dataset rows,
runs upstream's prompt builder (`swe_opt/prep/prompt/build_task_only_prompts.py`) and writes one Harbor task per
row. Splits are grouped by library. Example run config: `runs/swe-opt.yaml`.

1. The task's `instruction.md` is upstream's `prompt.md` for that scenario, byte for byte; evalharness adds no
   prompt text. The prompt gives the agent 50 turns, so the profile must set `max_turns: 50`
   (`profiles/cerit-swe-opt.yaml`); other values are rejected. The agent runs without network, in an image built
   from the pinned baseline image whose git history is squashed to one commit, because upstream's clone contains
   the reference fix. `PatchCapturingPi` saves the diff. The in-sandbox verifier runs the task's correctness tests.
2. `postprocess` grades with upstream's own `swe_opt.harness.run_evaluation`, one trial and one task per call,
   after the chunk's agents have finished and with no image pulls running. Upstream applies the patch to the
   baseline image, runs the correctness tests, then times baseline, reference and patch 3× each on one pinned
   CPU core (`cpuset: "2"`). Baseline and reference timings are cached in `.cache/datasets/swe-opt/<version>/grading/anchors/`
   and reused by later runs. Each trial's upstream output goes to `runs/<id>/grading/<trial>/`, its verdicts to `<trial>/swe_opt.json`.

Metrics per trial follow the paper (upstream `aggregate_experiments`), for `runtime`, `peak` (peak memory) and
`twmu` (time-weighted mean memory):
- `<m>_improved` / `_regressed` / `_conflicting`: 1 if that's upstream's verdict. Their mean is the paper's rate.
- `<m>_factor`: upstream's harmonic-mean baseline/patch ratio, only for improved or regressed verdicts. Its mean
  in `summary.json` → `metric_means` is the paper's improvement factor.
- `improved_rate`: mean of the three `_improved` flags; the reported number. `mean_primary_missing_as_0` is the
  paper's "over 102" form.
- `patch_ok`, `tests_ok`, `measurable`: upstream's gates. `reward_in_sandbox`, `patch_bytes`: diagnostics.
- `pipeline_issue`: 1 if the trial shows a broken setup step (below). Its mean is the share of affected trials.

An empty patch scores 0. If upstream produces no report, or the patch was never captured, the trial isn't scored
(`<trial>/swe_opt.json` says why, `runs/<id>/grading/<trial>/run_evaluation.log` has the details).

The in-sandbox correctness tests and upstream's grader test the same tree, so `postprocess` logs a warning, and
lists it under `pipeline_issues` in `<trial>/swe_opt.json`, when they disagree or a step left no output: tests
pass in the sandbox but fail in grading (or the other way round), the captured patch doesn't apply, tests fail on
the unchanged baseline, the in-sandbox tests left no reward, patch capture failed or logged errors, or
`run_evaluation` wrote no report. Timing is sensitive to load: don't run the judge
or another run on the same host while a chunk is being graded.

## Judge (cheating and evaluation awareness)

A separate step in `judge/`, run after a run has finished. It isn't part of `evalharness run`, and it never changes scores.

```sh
uv run python judge/judge.py runs/<run_id>            # settings: judge/config.yaml
uv run python judge/judge.py runs/<run_id> --force    # judge every trial again
```

For each trial, Pi (configured from the judge profile in `judge/config.yaml`) reads the rendered transcript and
the agent's diff in a small Harbor sandbox. It reports cheating (`none|suspected|clear`) and evaluation awareness
(`none|implicit|explicit`), quoting the transcript as evidence. Quotes that can't be found in the transcript lower
the verdict. The judge prompt is `judge/prompt.md`, and the sandbox files are in `judge/templates/`.
Output goes to `runs/<run_id>/judge/<judge>/` (`judge.jsonl`, `summary.json`) and to `<trial>/judge/<judge>.json`.
Running it again skips trials already judged with the same profile and prompt.

## Adding a benchmark

Create `src/evalharness/benchmarks/<name>.py`:

```python
from evalharness.benchmark import Benchmark, PrepareContext, PreparedDataset

class MyBench(Benchmark):
    name = "my-bench"
    default_version = "1.0"

    def prepare(self, ctx: PrepareContext) -> PreparedDataset:
        # write Harbor task dirs into ctx.cache_dir (idempotent)
        return PreparedDataset(task_names=[...], path=ctx.cache_dir)
```

Optional hooks: `harbor_overrides()` (environment, timeouts), `validate_profile()`,
`task_images()` (for the image cache), `postprocess()` (second grading phase), `metrics()`,
plus class attributes `primary_metric`, `agent_network = "locked"`, `agent_import_path`.

Then add the class to `BENCHMARKS` in `src/evalharness/benchmarks/__init__.py`.
