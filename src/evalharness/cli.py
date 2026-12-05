"""Command line: `evalharness prepare <benchmark> | run <setup.yaml | run-dir>`, run from the project folder."""

import argparse
import os
import sys
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.pi_build import build_pi
from evalharness.prepare import prepare
from evalharness.run import run

CACHE_ROOT = Path(".cache")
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
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            print(prepare(args.benchmark, DATASETS_ROOT))
            print(build_pi(CACHE_ROOT))  # PREP-14
            return 0
        run(args.target, RUNS_ROOT, DATASETS_ROOT, CACHE_ROOT, ENV_FILE, ["harbor"], os.environ)
    except EvalHarnessError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
