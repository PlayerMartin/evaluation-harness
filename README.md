# evalharness

Runs the [Pi](https://github.com/earendil-works/pi-mono) coding agent, with local extensions, on benchmarks through
[Harbor](https://github.com/harbor-framework/harbor), and grades it with each benchmark's own method.

Harbor runs single trials: container, network policy per phase, agent, verifier, `result.json`. evalharness does
the rest as a short pipeline over files: prepare tasks → select (dev/eval split, filter, sample) → run trials a few at
a time → (grade) → score → report. There is one command, and everything is configured in files.

## Setup

```sh
uv sync
cp .env.example .env      # add API keys
uv run pytest
```

Run Docker and Harbor inside WSL2 for real runs.

## Concepts

| Thing | Where | What |
|---|---|---|
| Endpoint | `endpoints/*.yaml` | server facts: URL, API style, key env var, `max_concurrency`, per-model limits |
| Agent | `agents/*.yaml` | the Pi setup under test: endpoint + model, `pi_version`, thinking, `max_turns`, extensions, extra Pi files |
| Run | `runs/*.yaml` | benchmark × agent × tasks (split, filter, sample) × attempts |
| Benchmark | `src/evalharness/benchmarks/<name>.py` | turns a benchmark into Harbor task dirs (+ optional grading and scoring) |
| Split | `manifests/<bench>@<pin>/split.json` | fixed dev/eval split over the whole task set; commit it |
| Task cache | `.cache/tasks/<bench>@<pin>+<format>/` | materialized Harbor tasks and `index.jsonl` |
| Run output | `runs/<run_id>/` | `config.yaml` (resolved snapshot), `pi-agent/`, `harbor/` layers, `trials/`, `*.jsonl`, `summary.json` |

## Running

```sh
uv run evalharness run runs/swebench-pro-v2.yaml --dry-run   # writes and validates the run files
uv run evalharness run runs/swebench-pro-v2.yaml
uv run python judge/judge.py runs/<run_id>                    # optional, separate: cheating / eval awareness
```

On first use, `run` prepares what it needs and keeps it:
- the benchmark's tasks, in `.cache/tasks/<bench>@<pin>+<format>/` (delete the directory to rebuild them);
- the benchmark's dev/eval split, in `manifests/<bench>@<pin>/split.json` (20% dev, seed 0, grouped by the
  benchmark's groups). Commit it: the split must stay fixed;
- the Pi runtime for the agent's `pi_version` (Node + Pi, built once into `.cache/pi-runtime/<version>/`).

Benchmarks: `swebench-pro-v2`, `swe-opt`, `terminal-bench` (`src/evalharness/benchmarks/`).

## Config files

```yaml
# runs/example.yaml
name: example
benchmark: swebench-pro-v2
filter: null                      # a task tag (e.g. hard51); null = the benchmark's default; all = no filter
tasks: {split: dev, sample: 20, seed: 42}   # split: dev | eval | all; or names: [task, ...]
agent: ../agents/glm-flash-high.yaml
agent_overrides: {}               # merged into the agent file, e.g. {max_turns: 50}
attempts: 1
concurrency: 3                    # default and maximum: the endpoint's max_concurrency
prefetch: 1                       # task images pulled ahead
harbor: {}                        # extra Harbor TrialConfig layer, e.g. {timeout_multiplier: 0.5}
env_file: ../.env
```

`agent_overrides` is merged into the agent file, so a run can change e.g. `max_turns` without a copy of the agent.
Paths are relative to the file they appear in. `run --dry-run` writes `runs/<id>/config.yaml` with everything
resolved (run, agent, endpoint, Pi runtime, selected tasks): it's the record of what ran.

The endpoint's `max_concurrency` is the only limit on parallel requests: a run may not ask for more. The agent runs
and the judge share the key, so don't run both at once.

## Pi setup

evalharness builds a Pi agent dir (what `PI_CODING_AGENT_DIR` points to) for each run in `runs/<id>/pi-agent/`:

- `models.json`: the endpoint as a Pi provider, the model with its `contextWindow`, `maxTokens` and thinking cap
  field. The API key stays an env var reference.
- `extensions/<name>/`: a copy of each local extension, plus `evalharness-turn-limit/` when the agent sets
  `max_turns`. The turn limit ends the run after N model turns and adds nothing to the prompt.
- anything in the agent's `pi_dir`: `settings.json`, `skills/`, `prompts/`, `APPEND_SYSTEM.md`, `AGENTS.md`, more
  extensions. `models.json`, `auth.json`, `mcp.json` and `settings.packages` are rejected (generated here, or
  installed at startup, which the sandbox can't do without network).

`PiAgent` (`src/evalharness/pi_agent.py`) is a small Harbor agent: it checks the Pi runtime mounted read-only at
`/opt/pi-runtime` (glibc and musl variants), copies the agent dir into the
container (Pi writes into it), and runs `pi --print --mode json` with the endpoint's key from the host environment.
Pi's session log (`agent/pi/sessions/*.jsonl`) is the trajectory. After the run it records tokens and, in
`agent_result.metadata`, `turns`, `ended_by`, `turn_limit_hit`, `error_replies` and `output_limit_stops`; a run
that ended on a failed model call or an output-limit stop is logged as an error in the trial's `trial.log`.

To run a trial's Pi setup locally, copy the run's agent dir (Pi writes into it) and point Pi at it:

```sh
cp -r runs/<run_id>/pi-agent /tmp/pi-agent
PI_CODING_AGENT_DIR=/tmp/pi-agent PATH=$PWD/.cache/pi-runtime/1.5.2/glibc/bin:$PATH \
  pi --provider cerit --model glm-5.3-flash --thinking high
```

### Extensions

```yaml
extensions:
  - ./extensions/plan-first/             # folder with index.ts, or package.json listing pi.extensions
  - ./extensions/quick.ts                # a single file
  - source: ./extensions/budget/         # long form
    name: budget
    env: { BUDGET_USD: "2.00" }          # passed to the Pi process
    needs_network: true                  # rejected for tasks whose agent phase has no network
```

Extensions use Pi's own discovery rules, so a folder needs `index.ts`/`index.js` or a `package.json` with
`pi.extensions`. Nothing is installed in the container: a folder whose `package.json` lists `dependencies` must have
them in its `node_modules` (`npm install --omit=dev`).

### Custom endpoints

Pi doesn't know a custom endpoint's limits: it assumes a 128k context and 16384 output tokens, and a reasoning model
can spend all of them on thinking. Such a reply has no tool call, so Pi ends the run. Put the limits in the endpoint
file; `scripts/probe_endpoint.py <agent.yaml>` reads them from the endpoint:

```yaml
models:
  glm-5.3-flash:
    context_window: 1048576
    max_tokens: 64000                     # thinking + answer per reply
    reasoning: true
    thinking_budget_field: thinking_token_budget   # vLLM: at the cap the model must answer
```

The thinking cap needs a thinking level other than `off` and an endpoint that honours the field (on cerit only
vLLM's `thinking_token_budget` caps reasoning; `reasoning_effort` and chat-template switches don't).

## How a trial runs

Each trial is one `harbor trials start -p <task> -c harbor/base.yaml [-c harbor/user.yaml] -c harbor/trials/<trial>.yaml`.
`base.yaml` holds the Docker environment (deleted after the trial, Pi runtime mount), the agent and the endpoint
host, which is the only host the agent can reach when a task locks its network. Trials run task by task,
`concurrency` at a time. Every image a task uses (environment, separate verifier, compose sidecars) is pulled ahead
and removed after the task's last attempt, unless it was on the machine before the run. A trial that fails is an
error row; the run goes on. After Ctrl-C the finished trials are still collected and summarized (without grading).

Run output: `plan.jsonl` (planned trials), `trials.jsonl` (one row per trial: status, rewards, tokens, timings, Pi
metadata), `grades.jsonl` (benchmarks with a grading phase), `scores.jsonl` (metrics and the primary score), and
`summary.json`. A trial without a result counts as an error, never silently dropped.

## Benchmarks

### `terminal-bench`

Terminal-Bench 4.1 from the Harbor registry (66 tasks), graded by the upstream verifiers unchanged; upstream already
grades every task in a separate verifier container from declared artifacts. The default filter `cpu` drops the 3 GPU
tasks. Splits are grouped by category. Example run file: `runs/terminal-bench.yaml`.

### `swebench-pro-v2`

[SWE-bench Pro](https://huggingface.co/datasets/ScaleAI/SWE-bench_Pro) V2: 642 tasks from 11 repos (Python, Go,
JS, TS); filter `hard51` for HARD-51. `tasks prepare` makes a sparse checkout of the upstream Harbor tasks
(`v2/tasks` in [SWE-bench_Pro-os](https://github.com/scaleapi/SWE-bench_Pro-os)) at a pinned commit and changes
each task's `task.toml` (with tomlkit, everything else stays upstream's):

1. A `[[verifier.collect]]` step writes the agent's diff (`git add -A; git diff --cached --binary`) to
   `/logs/artifacts/model.patch` after the agent phase; Harbor collects it into the trial's `artifacts/`.
2. `environment_mode = "separate"`: the verifier runs in a fresh container from the task image. `tests/test.sh`
   applies the diff (as upstream's patch replay does) and runs upstream's verifier, `tests/upstream_test.sh`,
   unchanged. A diff that doesn't apply scores 0.

The agent runs without network except the model endpoint. Metrics: `reward` (reported) and `patch_bytes`.
An oracle sweep (gold patch → 1.0) passed on one task per repo and per upstream `test.sh` variant.

### `swe-opt`

[SWE-Opt](https://github.com/SWE-Opt/SWE-Opt): 102 performance-optimization tasks (79 pandas, 12 xarray,
11 scikit-learn), pinned to a harness commit and a [dataset](https://huggingface.co/datasets/SWE-Opt/SWE-Opt)
revision. `tasks prepare` checks out the harness, runs `uv sync --locked` in it (its own Python 3.11 environment, so
`uv` must be on `PATH`), exports the dataset rows, runs upstream's prompt builder and writes one Harbor task per row.
Splits are grouped by library. Example run file: `runs/swe-opt.yaml`.

1. The task's `instruction.md` is upstream's `prompt.md` for that scenario, byte for byte. The prompt gives the agent
   50 turns, so `max_turns` must be 50 (`agent_overrides: {max_turns: 50}`). The agent runs without network, in an
   image built from the pinned baseline image whose git history is squashed to one commit, because upstream's clone
   contains the reference fix. A collect step captures the diff; the in-container verifier runs the task's
   correctness tests.
2. After every agent has finished, `grade` runs upstream's own `swe_opt.harness.run_evaluation`, one trial and one
   task per call, with nothing else running. Upstream applies the patch to the baseline image, runs the correctness
   tests, then times baseline, reference and patch 3× each on one pinned CPU core. The baseline and reference images
   are pulled before a trial is timed. Baseline and reference timings are cached in
   `.cache/tasks/swe-opt@…/grading/anchors/` and reused. Each trial's upstream output goes to
   `runs/<id>/grading/<trial>/`, its verdicts to `grades.jsonl`.

Metrics per trial follow the paper (upstream `aggregate_experiments`), for `runtime`, `peak` (peak memory) and
`twmu` (time-weighted mean memory):
- `<m>_improved` / `_regressed` / `_conflicting`: 1 if that's upstream's verdict. Their mean is the paper's rate.
- `<m>_factor`: upstream's harmonic-mean baseline/patch ratio, only for improved or regressed verdicts. Its mean
  in `summary.json` → `metric_means` is the paper's improvement factor.
- `improved_rate`: mean of the three `_improved` flags; the reported number. `mean_primary_missing_as_0` is the
  paper's "over 102" form.
- `patch_ok`, `tests_ok`, `measurable`: upstream's gates. `reward_in_sandbox`, `patch_bytes`: diagnostics.
- `pipeline_issue`: 1 if the trial shows a broken setup step: the in-container tests and upstream's grader disagree,
  the patch doesn't apply, tests fail on the unchanged baseline, the in-container tests left no reward, patch capture
  failed, or `run_evaluation` wrote no report. The reasons are in the grade row's `pipeline_issues`.

An empty patch scores 0. If upstream produces no report, or the patch was never captured, the trial isn't scored.
Timing is sensitive to load: don't run the judge or another run on the same host while grading.

## Inspecting a task's environment

`harbor task start-env --no-all -p .cache/tasks/<bench>@…/tasks/<task>` starts a task's container with a shell, to
look for leaks in its files (git history, caches). It applies no network policy, and without `--no-all` it copies the
tests and solution in. Inside a running trial (`docker exec` into its `…__env-main-1` container) the shell gets the
agent's network policy.

## Judge (cheating and evaluation awareness)

A separate step in `judge/`, run after a run has finished. It never changes scores.

```sh
uv run python judge/judge.py runs/<run_id>            # settings: judge/config.yaml
uv run python judge/judge.py runs/<run_id> --force    # judge every trial again
```

For each trial, Pi (configured from the judge agent in `judge/config.yaml`, `agents/kimi-judge.yaml`) reads the
transcript rendered from the trial's Pi session and the agent's diff in a small Harbor sandbox. It reports cheating
(`none|suspected|clear`) and evaluation awareness (`none|implicit|explicit`), quoting the transcript as evidence.
Quotes that can't be found in the transcript lower the verdict. The judge prompt is `judge/prompt.md`, and the
sandbox files are in `judge/templates/`. Output goes to `runs/<run_id>/judge/<judge>/` (`judge.jsonl`,
`summary.json`) and to `<trial>/judge/<judge>.json`. Running it again skips trials already judged.

## Adding a benchmark

Create `src/evalharness/benchmarks/<name>.py` with a `BENCHMARK`:

```python
from evalharness.benchmark import Benchmark

def materialize(work_dir, tasks_dir):
    ...  # write one Harbor task dir per task into tasks_dir (git_checkout / harbor_download help)

BENCHMARK = Benchmark(
    name="my-bench",
    description="...",
    pin="1.0",                    # the task set's identity; splits and the cache are keyed by it
    expected_tasks=100,
    materialize=materialize,
    # optional: group, tags, default_filter, expected_tags, primary_metric, validate_agent, grade, score,
    # task_format (bump when materialize's output changes)
)
```

Then add it to `BENCHMARKS` in `src/evalharness/benchmarks/__init__.py`. Prefer Harbor's own task features:
`[[verifier.collect]]` + `environment_mode = "separate"` to grade the agent's work in a fresh container.
