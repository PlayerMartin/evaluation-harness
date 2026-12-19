"""The task copies the offline and no-op trials run (ACC-6, ACC-7)."""

import shutil
from pathlib import Path

import tomlkit

from evalharness.acceptance.entity import LOCKFILES, AcceptanceTask
from evalharness.acceptance.gates.time_ids import all_time_texts
from evalharness.acceptance.probe import NOP_FILE, NOP_SOLVE, SHIPPED_DIFF, TEXTS_FILE


def fresh_copy(task: AcceptanceTask, out: Path) -> Path:
    if out.exists():  # a resumed run copies again
        shutil.rmtree(out)
    shutil.copytree(task.dir, out)
    return out


def offline_copy(task: AcceptanceTask, out: Path) -> Path:
    """ACC-6: the task with its verifier offline."""
    copy = fresh_copy(task, out)
    doc = tomlkit.parse((copy / "task.toml").read_text(encoding="utf-8"))
    doc["verifier"]["network_mode"] = "no-network"  # pyright: ignore[reportIndexIssue]
    (copy / "task.toml").write_text(tomlkit.dumps(doc), encoding="utf-8", newline="\n")
    return copy


def nop_copy(task: AcceptanceTask, out: Path) -> Path:
    """ACC-7: the task with a solve.sh that prints the probe (probe.py) and adds one empty file."""
    copy = fresh_copy(task, out)
    shutil.rmtree(copy / "solution")
    (copy / "solution").mkdir()
    # ACC-24: lockfiles in any folder, as the gate ignores them.
    excludes = " ".join(f"':(exclude,glob)**/{name}'" for name in LOCKFILES)
    solve = NOP_SOLVE.format(
        repo_dir=task.repo_dir,
        texts_file=TEXTS_FILE,
        nop_file=NOP_FILE,
        lockfile_excludes=excludes,
        shipped_diff=SHIPPED_DIFF,
    )
    (copy / "solution" / "solve.sh").write_text(solve, encoding="utf-8", newline="\n")
    texts = "".join(text + "\n" for text in all_time_texts(task))
    (copy / "solution" / TEXTS_FILE).write_text(texts, encoding="utf-8", newline="\n")
    return copy
