"""Stands in for `docker`: containers are the lines `<id> <project>` of the file given first."""

import sys
from pathlib import Path

containers = Path(sys.argv[1])
lines = containers.read_text(encoding="utf-8").splitlines() if containers.exists() else []
if sys.argv[2] == "ps":
    sys.stdout.writelines(f"{line}\n" for line in lines)
elif sys.argv[2] == "rm":
    left = [line for line in lines if line.split()[0] not in sys.argv[4:]]
    containers.write_text("\n".join(left), encoding="utf-8")
