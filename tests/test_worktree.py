"""scripts/worktree.py: worktrees that share the main checkout's data."""

import subprocess
import sys
from pathlib import Path

import pytest
import worktree

UV = [sys.executable, "-c", "pass"]


def git(cwd: Path, *args: str) -> None:
    identity = ["-c", "user.name=test", "-c", "user.email=test@localhost"]
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "main"
    write(root / ".gitignore", "runs\n.cache\n.env\ndatasets/*/tasks\n/.worktrees/\n")
    write(root / "datasets/bench/split.json", "{}")
    git(root, "init", "-b", "main")
    git(root, "add", ".")
    git(root, "commit", "-m", "init")
    write(root / "runs/old/summary.json", "{}")
    write(root / "datasets/bench/tasks/t1/task.toml", "")
    write(root / ".env", "KEY=1")
    return root


def test_add_shares_data(root: Path) -> None:
    worktree.add(root, "feature", UV)
    path = root / ".worktrees/feature"
    write(path / "runs/new/summary.json", "{}")
    write(path / ".cache/graph.json", "{}")
    assert (root / "runs/new/summary.json").is_file()
    assert (root / ".cache/graph.json").is_file()
    assert (path / "datasets/bench/tasks/t1/task.toml").is_file()
    assert (path / ".env").read_text(encoding="utf-8") == "KEY=1"
    assert worktree.git(path, ["status", "--porcelain"]) == ""


def test_remove_keeps_shared_data(root: Path) -> None:
    worktree.add(root, "feature", UV)
    write(root / ".worktrees/feature/runs/new/summary.json", "{}")
    worktree.remove(root, "feature")
    assert not (root / ".worktrees/feature").exists()
    assert "feature" not in worktree.git(root, ["branch"])
    for kept in ("runs/old/summary.json", "runs/new/summary.json", "datasets/bench/tasks/t1/task.toml", ".env"):
        assert (root / kept).is_file()


def test_remove_stops_on_uncommitted_changes(root: Path) -> None:
    worktree.add(root, "feature", UV)
    write(root / ".worktrees/feature/new.py", "")
    with pytest.raises(SystemExit, match="uncommitted"):
        worktree.remove(root, "feature")
    assert (root / ".worktrees/feature/new.py").is_file()


def test_remove_stops_on_unmerged_commits(root: Path) -> None:
    worktree.add(root, "feature", UV)
    path = root / ".worktrees/feature"
    write(path / "new.py", "")
    git(path, "add", ".")
    git(path, "commit", "-m", "work")
    with pytest.raises(SystemExit, match="not in main"):
        worktree.remove(root, "feature")
    assert (path / "new.py").is_file()


def test_remove_stops_on_unshared_data(root: Path) -> None:
    git(root, "worktree", "add", ".worktrees/feature", "-b", "feature", "main")
    write(root / ".worktrees/feature/.cache/graph.json", "{}")
    with pytest.raises(SystemExit, match="real folder"):
        worktree.remove(root, "feature")
    assert (root / ".worktrees/feature/.cache/graph.json").is_file()


def test_add_refuses_inside_a_worktree(root: Path) -> None:
    worktree.add(root, "feature", UV)
    with pytest.raises(SystemExit, match="main checkout"):
        worktree.add(root / ".worktrees/feature", "nested", UV)
