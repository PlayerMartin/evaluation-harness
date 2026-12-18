"""Command line: `evalharness prepare | run | regrade | accept`, run from the project folder."""

import argparse
import os
import sys
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.acceptance.accept import accept
from evalharness.pi_image import build_pi_image
from evalharness.prepare import prepare
from evalharness.regrade import regrade
from evalharness.run import run

DATASETS_ROOT = Path("datasets")
RUNS_ROOT = Path("runs")
ENV_FILE = Path(".env")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evalharness")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_parser = commands.add_parser("prepare", help="build datasets/<benchmark>/ and the pinned Pi")
    prepare_parser.add_argument("benchmark")
    run_parser = commands.add_parser("run", help="start a run from a setup file, or resume a run dir")
    run_parser.add_argument("target", type=Path, help="setup.yaml (new run) or runs/<run-dir> (resume)")
    regrade_parser = commands.add_parser("regrade", help="grade a run's trials without outcome.json again")
    regrade_parser.add_argument("run_dir", type=Path, help="runs/<run-dir>")
    regrade_parser.add_argument("--concurrency", type=int, help="regrades at once (default: the setup's)")
    accept_parser = commands.add_parser("accept", help="check which tasks of a dataset are fit for research use")
    accept_parser.add_argument("benchmark", nargs="?", help="dataset to check (a new run)")
    accept_parser.add_argument("--resume", type=Path, help="runs/<run-dir> to resume instead")
    accept_parser.add_argument("--concurrency", type=int, default=4, help="tasks checked at once (default: 4)")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            print(prepare(args.benchmark, DATASETS_ROOT, ["harbor"]))
            print(build_pi_image(["docker"]))  # PREP-14
            return 0
        if args.command == "accept":  # ACC-27
            if (args.benchmark is None) == (args.resume is None):
                raise EvalHarnessError("accept: give either a benchmark or --resume <run-dir>")
            summary = accept(
                args.benchmark,
                args.resume,
                args.concurrency,
                RUNS_ROOT,
                DATASETS_ROOT,
                ["harbor"],
                ["docker"],
                dict(os.environ),
            )
            print(summary)
            return 0
        if args.command == "regrade":
            regrade(args.run_dir, RUNS_ROOT, DATASETS_ROOT, ["harbor"], args.concurrency, os.environ)
            return 0
        run(args.target, RUNS_ROOT, DATASETS_ROOT, ENV_FILE, ["harbor"], ["docker"], os.environ)
    except EvalHarnessError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
