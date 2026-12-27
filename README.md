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
uv run evalharness graphify-index deepswe --split dev  # only for setups with `agent.features.graphify: true`
uv run evalharness run <setup.yaml>           # new run in runs/<name>-<timestamp>/
uv run evalharness run runs/<run-dir>         # resume an interrupted run
```

The run setup format is in `specs/03-run-setup.md`; results are in `specs/06-results.md`.

## Check

```sh
uv run ruff format && uv run ruff check && uv run pyright && uv run pytest
```
