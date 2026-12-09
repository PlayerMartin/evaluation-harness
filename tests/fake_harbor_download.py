"""Stands in for `harbor datasets download <org>/<name>@<digest> --export -o <dir>`: copies a fixture dataset.

argv: <fixture dir> datasets download <ref> --export -o <dir>. The fixture dir holds one dir per dataset name; the
ref is appended to <fixture dir>/../download-refs.txt. An unknown name fails like a missing registry dataset.
"""

import shutil
import sys
from pathlib import Path


def main() -> None:
    fixtures, args = Path(sys.argv[1]), sys.argv[2:]
    if args[:2] != ["datasets", "download"] or "--export" not in args:
        sys.exit(f"fake harbor: unexpected arguments {args}")
    ref = args[2]
    with (fixtures.parent / "download-refs.txt").open("a", encoding="utf-8", newline="\n") as refs:
        refs.write(ref + "\n")
    name = ref.split("@")[0].split("/")[-1]
    if not (fixtures / name).is_dir():
        sys.exit(f"Dataset {ref} not found")
    shutil.copytree(fixtures / name, Path(args[args.index("-o") + 1]) / name)
    print(f"Successfully downloaded {name}")


if __name__ == "__main__":
    main()
