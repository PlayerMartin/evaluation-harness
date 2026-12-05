"""Command line: `evalharness prepare <benchmark>`. Paths are relative to the project folder."""

import argparse
import sys
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.pi_build import build_pi
from evalharness.prepare import prepare

CACHE_ROOT = Path(".cache")
DATASETS_ROOT = Path("datasets")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evalharness")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_parser = commands.add_parser("prepare", help="build datasets/<benchmark>/ and the pinned Pi")
    prepare_parser.add_argument("benchmark")
    args = parser.parse_args(argv)
    try:
        print(prepare(args.benchmark, DATASETS_ROOT))
        print(build_pi(CACHE_ROOT))  # PREP-14
    except EvalHarnessError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
