"""Command line: `evalharness prepare | run | regrade | accept` and the extensions' own, run from the project folder."""

import argparse
import io
import os
import sys
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.acceptance import accept
from evalharness.dataset import DATASETS_ROOT
from evalharness.extensions import EXTENSIONS
from evalharness.pi_image import build_pi_image
from evalharness.prepare import prepare
from evalharness.regrade import regrade
from evalharness.run import run

RUNS_ROOT = Path("runs")
ENV_FILE = Path(".env")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evalharness")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_parser = commands.add_parser("prepare", help="build datasets/<benchmark>/ and the pinned Pi")
    prepare_parser.add_argument("benchmark")
    for extension in EXTENSIONS:
        if extension.add_command is not None:
            extension.add_command(commands)
    run_parser = commands.add_parser("run", help="start a run from a setup file, or resume a run dir")
    run_parser.add_argument("target", type=Path, help="setup.yaml (new run) or runs/<run-dir> (resume)")
    regrade_parser = commands.add_parser("regrade", help="grade a run's trials without outcome.json again")
    regrade_parser.add_argument("run_dir", type=Path, help="runs/<run-dir>")
    regrade_parser.add_argument("--concurrency", type=int, help="regrades at once (default: the setup's)")
    accept_parser = commands.add_parser("accept", help="check which tasks of a dataset are fit for research use")
    accept_parser.add_argument("benchmark", nargs="?", help="dataset to check (a new run)")
    accept_parser.add_argument("--resume", type=Path, help="runs/<run-dir> to resume instead")
    accept_parser.add_argument("--regrade", type=Path, help="runs/<run-dir> to judge again from its trials instead")
    accept_parser.add_argument("--concurrency", type=int, default=4, help="tasks checked at once (default: 4)")
    args = parser.parse_args(argv)
    # Task ids and test names hold any character; a console or pipe in a narrower encoding (Windows' cp1252) would
    # crash the run at its progress line, so what it can't show becomes `?`.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace")
    try:
        if args.command == "prepare":
            prepare_command(args)
        elif "run_command" in args:
            args.run_command(args)
        elif args.command == "run":
            run_command(args)
        elif args.command == "regrade":
            regrade_command(args)
        else:
            accept_command(args)
    except EvalHarnessError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def prepare_command(args: argparse.Namespace) -> None:
    print(prepare(args.benchmark, DATASETS_ROOT, ["harbor"]))
    print(build_pi_image(["docker"]))  # PREP-14


def run_command(args: argparse.Namespace) -> None:
    run(args.target, RUNS_ROOT, DATASETS_ROOT, EXTENSIONS, ENV_FILE, ["harbor"], ["docker"], os.environ)


def regrade_command(args: argparse.Namespace) -> None:
    regrade(args.run_dir, RUNS_ROOT, DATASETS_ROOT, ["harbor"], args.concurrency, os.environ)


def accept_command(args: argparse.Namespace) -> None:
    """ACC-27: exactly one of a benchmark, --resume and --regrade."""
    if sum(target is not None for target in (args.benchmark, args.resume, args.regrade)) != 1:
        raise EvalHarnessError("accept: give one of a benchmark, --resume <run-dir> or --regrade <run-dir>")
    if args.concurrency < 1:
        raise EvalHarnessError("--concurrency must be at least 1")
    if args.regrade is not None:
        print(accept.regrade(args.regrade, DATASETS_ROOT, ["harbor"]))
    elif args.resume is not None:
        print(accept.resume(args.resume, args.concurrency, DATASETS_ROOT, ["harbor"], ["docker"]))
    else:
        print(accept.start(args.benchmark, args.concurrency, RUNS_ROOT, DATASETS_ROOT, ["harbor"], ["docker"]))


if __name__ == "__main__":
    sys.exit(main())
