# EvalHarness

Runs the [Pi](https://pi.dev) coding agent through [Harbor](https://github.com/harbor-framework/harbor) on
benchmarks and records, per trial, whether the task was solved and how many tokens and turns it took. Built for
harness engineering: iterate on the dev split, run the final harness once on the eval split.

- `specs/`: what EvalHarness does (requirements and scenarios). Start with `specs/README.md`.
- `AGENTS.md`: how the code is written.

## Setup

```sh
uv sync
cp .env.example .env              # add the endpoint's API key
sudo apt install -y libatomic1    # WSL/Ubuntu: needed by pyright's bundled Node
```

Docker must be running for real runs.

## Use

```sh
uv run evalharness prepare deepswe            # once: build datasets/deepswe/ (tasks + split)
uv run evalharness run <setup.yaml>           # new run in runs/<name>-<timestamp>/
uv run evalharness run runs/<run-dir>         # resume an interrupted run
```

Several runs or local commands, one after another (`specs/09-scheduler.md`, Windows only):

```sh
uv run --no-sync python scripts/scheduler/scheduler.py add <setup.yaml>
uv run --no-sync python scripts/scheduler/scheduler.py list
uv run --no-sync python scripts/scheduler/scheduler.py work    # keeps the queue going
```

From a worktree it works the same. From any other folder, give uv the main checkout too:
`uv run --no-sync --project <main> python <main>/scripts/scheduler/scheduler.py …`. If `stop` doesn't end an item,
`kill` does; if the scheduler itself is broken: `taskkill /T /F /PID <number in runs/queue/<id>.pid>`.

The run setup format is in `specs/03-run-setup.md`; results are in `specs/06-results.md`.

## Check

```sh
uv run ruff format && uv run ruff check && uv run pyright && uv run pytest
```
