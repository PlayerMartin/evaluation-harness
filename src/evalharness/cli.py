from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
import yaml
from typer.core import TyperGroup

from evalharness import EvalHarnessError
from evalharness import registry as registry_mod
from evalharness.benchmark import PrepareContext
from evalharness.config import load_run_config
from evalharness.harbor import agent_config
from evalharness.pi_runtime import build_runtime, read_manifest, runtime_dir
from evalharness.profile import load_profile
from evalharness.results import load_records, summarize
from evalharness.runner import execute, plan_run
from evalharness.splits import create_split, load_split, save_split
from evalharness.workspace import Workspace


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
benchmarks_app = typer.Typer(no_args_is_help=True, help="List benchmark plugins.")
profile_app = typer.Typer(no_args_is_help=True, help="Inspect agent profiles.")
split_app = typer.Typer(no_args_is_help=True, help="Create and show dev/eval splits.")
runtime_app = typer.Typer(no_args_is_help=True, help="Build the Node + Pi runtime mounted into trials.")
app.add_typer(benchmarks_app, name="benchmarks")
app.add_typer(profile_app, name="profile")
app.add_typer(split_app, name="split")
app.add_typer(runtime_app, name="runtime")

RootOpt = Annotated[Path, typer.Option("--root", help="Workspace root (manifests/, runs/, .cache/)")]


@benchmarks_app.command("list")
def benchmarks_list() -> None:
    reg = registry_mod.discover()
    for name in reg.names():
        cls = reg.benchmarks[name]
        typer.echo(f"{name:24} {cls.default_version:12} {cls.description}")
    for origin, error in reg.errors.items():
        typer.secho(f"{origin:24} FAILED TO LOAD: {error}", fg=typer.colors.YELLOW)


@profile_app.command("check")
def profile_check(path: Path) -> None:
    """Validate a profile and show what Harbor will receive."""
    profile = load_profile(path)
    typer.echo(f"profile: {profile.name}  hash: {profile.content_hash()}")
    for ext in profile.extensions:
        net = "  [needs network]" if ext.needs_network else ""
        typer.echo(f"  extension {ext.resolved_name:20} {ext.source}{net}")
    typer.echo("\nHarbor agent config:")
    typer.echo(yaml.safe_dump(agent_config(profile, "<benchmark agent>"), sort_keys=False))


@split_app.command("create")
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
    prepared = bench.prepare(PrepareContext(version=version, cache_dir=ws.dataset_cache(bench.name, version)))
    split = create_split(bench.name, version, prepared.task_names, dev_fraction, seed, prepared.groups or None)
    path = save_split(split, ws.manifests, force=force)
    typer.echo(f"{path}: {len(split.dev)} dev / {len(split.eval)} eval")


@split_app.command("show")
def split_show(
    benchmark: str,
    version: Annotated[str | None, typer.Option()] = None,
    root: RootOpt = Path("."),
) -> None:
    ws = Workspace(root.resolve())
    bench = registry_mod.discover().get(benchmark)
    split = load_split(ws.manifests, bench.name, version or bench.default_version)
    typer.echo(
        f"{split.benchmark}@{split.version}: {len(split.dev)} dev / {len(split.eval)} eval "
        f"(seed {split.seed}, created {split.created_at})"
    )


@runtime_app.command("build")
def runtime_build(
    pi_version: Annotated[str | None, typer.Argument(help="Pi version, e.g. 1.5.2")] = None,
    profile: Annotated[Path | None, typer.Option(help="Take the version from this profile")] = None,
    force: Annotated[bool, typer.Option(help="Rebuild even if it exists")] = False,
    root: RootOpt = Path("."),
) -> None:
    """Build the runtime for a Pi version (Node + Pi in .cache/pi-runtime/<version>)."""
    version = pi_version or (load_profile(profile).pi_version if profile else None)
    if not version:
        _fail("Give a Pi version or a --profile that pins pi_version")
    build_runtime(root.resolve(), version, force=force, log=typer.echo)


@runtime_app.command("show")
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
def run(
    config: Path,
    dry_run: Annotated[bool, typer.Option(help="Write and validate Harbor configs without running")] = False,
    resume: Annotated[str | None, typer.Option(help="Run id to resume")] = None,
    force_prepare: Annotated[bool, typer.Option(help="Re-prepare the benchmark's tasks")] = False,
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
def summary(run_dir: Path) -> None:
    """Summarize results of a run directory."""
    if not (run_dir / "run.json").is_file():
        _fail(f"{run_dir} is not a run directory (no run.json)")
    typer.echo(json.dumps(summarize(load_records(run_dir)), indent=2))


if __name__ == "__main__":
    app()
