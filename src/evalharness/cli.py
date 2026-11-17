from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
import yaml
from typer.core import TyperGroup

from evalharness import EvalHarnessError
from evalharness.config import load_run
from evalharness.run import build_env, execute, plan, write_run_files


def _fail(message: str) -> None:
    typer.secho(message, fg=typer.colors.RED, err=True)
    raise typer.Exit(1)


class _CleanErrors(TyperGroup):
    """Expected failures (bad config, missing files, docker) end with a message, not a traceback."""

    def invoke(self, ctx):
        try:
            return super().invoke(ctx)
        except EvalHarnessError as exc:
            _fail(str(exc))
        except (ValueError, OSError, yaml.YAMLError) as exc:
            _fail(f"{type(exc).__name__}: {exc}")


app = typer.Typer(cls=_CleanErrors, no_args_is_help=True, help="Run the Pi agent on benchmarks via Harbor.")


@app.callback()
def main() -> None:
    """Everything is configured in files: runs/*.yaml, agents/*.yaml, endpoints/*.yaml."""


@app.command()
def run(
    config: Path,
    dry_run: Annotated[bool, typer.Option(help="Write the run files and validate them without running")] = False,
) -> None:
    """Run a benchmark with an agent, as described by a run file.

    Prepares the benchmark's tasks, its dev/eval split and the Pi runtime on first use."""
    cfg = load_run(config)
    root = Path.cwd()
    p = plan(cfg, root, log=typer.echo)
    env = build_env(cfg.env_file, None if dry_run else p.agent.endpoint_config.api_key_env)
    write_run_files(p)
    typer.echo(f"run {p.run_id}: {len(p.tasks)} tasks x {cfg.attempts} attempts -> {p.run_dir}")
    if dry_run:
        typer.echo(f"[dry-run] config snapshot: {p.run_dir / 'config.yaml'}")
        return
    typer.echo(json.dumps(execute(p, env, root=root, log=typer.echo), indent=2))


if __name__ == "__main__":
    app()
