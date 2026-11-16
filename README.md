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
cp .env.example .env      # add API keys
uv run pytest
```

Run Docker and Harbor inside WSL2 for real runs.

## Concepts

| Thing | Where | What |
|---|---|---|
| Agent profile | `profiles/*.yaml` | model, API-key env var name, Pi version, thinking, extensions |
| Benchmark plugin | `src/evalharness/benchmarks/<name>/plugin.py` | turns a benchmark into Harbor tasks |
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
(`src/evalharness/agents/configured_pi.py`) subclasses Harbor's Pi agent. It uploads each extension
to `/opt/evalharness/pi-ext/` (never into the task repo) and passes `--extension <entry>` for each
entry point. Nothing is installed in the container: a directory whose `package.json` lists
`dependencies` must already have them in its `node_modules` (run `npm install --omit=dev` in it),
or the profile is rejected. The profile hash includes extension file contents but skips `node_modules`.

## Adding a benchmark

Create `src/evalharness/benchmarks/<name>/__init__.py` and `plugin.py`:

```python
from evalharness.core.benchmark import Benchmark, PrepareContext, PreparedDataset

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

To remove a benchmark, delete its folder. External packages can register plugins under the
`evalharness.benchmarks` entry point group.
