from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Annotated

import click
import typer
import yaml

from evalharness.core import registry as registry_mod
from evalharness.core.benchmark import PrepareContext
from evalharness.core.collect import load_records, summarize
from evalharness.core.harbor_job import agent_config
from evalharness.core.pi_runtime import PiRuntimeError, build_runtime, read_manifest, runtime_dir
from evalharness.core.runconfig import load_run_config
from evalharness.core.runner import RunError, execute, plan_run
from evalharness.core.sampling import SplitError, create_split, load_split, save_split
from evalharness.core.workspace import Workspace
from evalharness.profiles import ProfileError, load_profile

app = typer.Typer(
    no_args_is_help=True, help="Run the Pi agent on benchmarks via Harbor."
)
benchmarks_app = typer.Typer(no_args_is_help=True, help="List benchmark plugins.")
profile_app = typer.Typer(no_args_is_help=True, help="Inspect agent profiles.")
split_app = typer.Typer(no_args_is_help=True, help="Create and show dev/eval splits.")
runtime_app = typer.Typer(no_args_is_help=True, help="Build the Node + Pi runtime mounted into trials.")
app.add_typer(benchmarks_app, name="benchmarks")
app.add_typer(profile_app, name="profile")
app.add_typer(split_app, name="split")
app.add_typer(runtime_app, name="runtime")

RootOpt = Annotated[
    Path, typer.Option("--root", help="Workspace root (manifests/, runs/, .cache/)")
]


def _fail(message: str) -> None:
    typer.secho(message, fg=typer.colors.RED, err=True)
    raise typer.Exit(1)


def clean_errors(func):
    """Expected failures (bad config, missing files, network, docker) end with a message, not a traceback."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except (typer.Exit, typer.Abort, click.exceptions.Exit, click.ClickException, click.Abort):
            raise
        except registry_mod.UnknownBenchmarkError as exc:
            _fail(str(exc.args[0]))
        except (ValueError, OSError, RuntimeError, yaml.YAMLError) as exc:  # incl. pydantic, JSON, RunError
            _fail(f"{type(exc).__name__}: {exc}" if not isinstance(exc, KNOWN_ERRORS) else str(exc))

    return wrapper


KNOWN_ERRORS = (RunError, ProfileError, SplitError, PiRuntimeError)


@benchmarks_app.command("list")
@clean_errors
def benchmarks_list() -> None:
    reg = registry_mod.discover()
    if not reg.benchmarks and not reg.errors:
        typer.echo(
            "No benchmarks installed. Add one under src/evalharness/benchmarks/<name>/."
        )
    for name in reg.names():
        cls = reg.benchmarks[name]
        typer.echo(f"{name:24} {cls.default_version:12} {cls.description}")
    for origin, error in reg.errors.items():
        typer.secho(f"{origin:24} FAILED TO LOAD: {error}", fg=typer.colors.YELLOW)


@profile_app.command("check")
@clean_errors
def profile_check(path: Path) -> None:
    """Validate a profile and show what Harbor will receive."""
    try:
        profile = load_profile(path)
    except (ProfileError, ValueError) as exc:
        _fail(str(exc))
        return
    typer.echo(f"profile: {profile.name}  hash: {profile.content_hash()}")
    for ext in profile.extensions:
        net = "  [needs network]" if ext.needs_network else ""
        typer.echo(f"  extension {ext.resolved_name:20} {ext.source}{net}")
    typer.echo("\nHarbor agent config:")
    typer.echo(
        yaml.safe_dump(agent_config(profile, "<benchmark agent>"), sort_keys=False)
    )


@split_app.command("create")
@clean_errors
def split_create(
    benchmark: str,
    version: Annotated[str | None, typer.Option()] = None,
    dev_fraction: Annotated[float, typer.Option()] = 0.2,
    seed: Annotated[int, typer.Option()] = 0,
    force: Annotated[bool, typer.Option(help="Replace an existing split")] = False,
    root: RootOpt = Path("."),
) -> None:
    ws = Workspace(root.resolve())
    bench = registry_mod.discover().get(benchmark)
    version = version or bench.default_version
    prepared = bench.prepare(
        PrepareContext(version=version, cache_dir=ws.dataset_cache(bench.name, version))
    )
    split = create_split(
        bench.name,
        version,
        prepared.task_names,
        dev_fraction,
        seed,
        prepared.groups or None,
    )
    try:
        path = save_split(split, ws.manifests, force=force)
    except SplitError as exc:
        _fail(str(exc))
        return
    typer.echo(f"{path}: {len(split.dev)} dev / {len(split.eval)} eval")


@split_app.command("show")
@clean_errors
def split_show(
    benchmark: str,
    version: Annotated[str | None, typer.Option()] = None,
    root: RootOpt = Path("."),
) -> None:
    ws = Workspace(root.resolve())
    bench = registry_mod.discover().get(benchmark)
    try:
        split = load_split(ws.manifests, bench.name, version or bench.default_version)
    except SplitError as exc:
        _fail(str(exc))
        return
    typer.echo(
        f"{split.benchmark}@{split.version}: {len(split.dev)} dev / {len(split.eval)} eval "
        f"(seed {split.seed}, created {split.created_at})"
    )


@runtime_app.command("build")
@clean_errors
def runtime_build(
    pi_version: Annotated[str | None, typer.Argument(help="Pi version, e.g. 1.5.2")] = None,
    profile: Annotated[Path | None, typer.Option(help="Take the version from this profile")] = None,
    force: Annotated[bool, typer.Option(help="Rebuild even if it exists")] = False,
    root: RootOpt = Path("."),
) -> None:
    """Build the runtime for a Pi version (Node + Pi in .cache/pi-runtime/<version>)."""
    try:
        version = pi_version or (load_profile(profile).pi_version if profile else None)
        if not version:
            _fail("Give a Pi version or a --profile that pins pi_version")
            return
        build_runtime(root.resolve(), version, force=force, log=typer.echo)
    except (PiRuntimeError, ProfileError) as exc:
        _fail(str(exc))


@runtime_app.command("show")
@clean_errors
def runtime_show(root: RootOpt = Path(".")) -> None:
    """List built runtimes."""
    base = runtime_dir(root.resolve(), "0").parent
    built = sorted(p for p in base.glob("*") if (p / "runtime.json").is_file()) if base.is_dir() else []
    if not built:
        typer.echo("No Pi runtimes built (evalharness runtime build <version>)")
    for path in built:
        m = read_manifest(path)
        typer.echo(f"{m['pi_version']}: {m['pi_package']}, Node {m['node_version']}, built {m['built_at']}  {path}")


@app.command()
@clean_errors
def run(
    config: Path,
    dry_run: Annotated[
        bool, typer.Option(help="Write and validate Harbor configs without running")
    ] = False,
    resume: Annotated[str | None, typer.Option(help="Run id to resume")] = None,
    force_prepare: Annotated[
        bool, typer.Option(help="Re-prepare the benchmark's tasks")
    ] = False,
    root: RootOpt = Path("."),
) -> None:
    """Run a benchmark with an agent profile, as described by a run config YAML."""
    ws = Workspace(root.resolve())
    cfg = load_run_config(config)
    plan = plan_run(cfg, ws, registry_mod.discover(), resume_run_id=resume, force_prepare=force_prepare)
    typer.echo(f"run {plan.run_id}: {len(plan.tasks)} tasks in {len(plan.chunks)} chunk(s)")
    summary = execute(plan, cfg, dry_run=dry_run, log=typer.echo)
    typer.echo(json.dumps(summary, indent=2))


@app.command()
@clean_errors
def summary(run_dir: Path) -> None:
    """Summarize results of a run directory."""
    if not (run_dir / "run.json").is_file():
        _fail(f"{run_dir} is not a run directory (no run.json)")
    typer.echo(json.dumps(summarize(load_records(run_dir)), indent=2))


if __name__ == "__main__":
    app()
