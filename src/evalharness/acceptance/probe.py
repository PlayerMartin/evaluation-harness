"""ACC-7: the no-op runs' task copy, whose solve.sh prints the repo's HEAD (ACC-5), and the HEAD it printed."""

import shutil
from pathlib import Path

from evalharness.acceptance.entity import AcceptanceTask

NOP_FILE = "acceptance-nop"
HEAD_PREFIX = "acceptance-head: "
# The HEAD for ACC-5 as a prefixed line on stdout (Harbor's agent/oracle.txt), then the one-file change.
NOP_SOLVE = """#!/bin/bash
cd {repo_dir}
g() {{ git -c safe.directory='*' "$@"; }}
echo "acceptance-head: $(g rev-parse HEAD)"
touch {nop_file}
g add -f {nop_file}
"""


def nop_copy(task: AcceptanceTask, out: Path) -> Path:
    """ACC-7, ACC-29: the task with a solve.sh that prints the HEAD and adds one empty file."""
    if out.exists():  # a resumed run copies again
        shutil.rmtree(out)
    shutil.copytree(task.dir, out)
    shutil.rmtree(out / "solution")
    (out / "solution").mkdir()
    solve = NOP_SOLVE.format(repo_dir=task.repo_dir, nop_file=NOP_FILE)
    (out / "solution" / "solve.sh").write_text(solve, encoding="utf-8", newline="\n")
    return out


def read_head(nop_dir: Path) -> str:
    """The HEAD the no-op run printed; empty when it printed none."""
    oracle_log = nop_dir / "agent" / "oracle.txt"
    text = oracle_log.read_text(encoding="utf-8", errors="replace") if oracle_log.is_file() else ""
    heads = [line[len(HEAD_PREFIX) :].strip() for line in text.splitlines() if line.startswith(HEAD_PREFIX)]
    return heads[0] if heads else ""
