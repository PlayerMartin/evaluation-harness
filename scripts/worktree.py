"""Add or remove a git worktree in .worktrees/ that shares the main checkout's runs, caches, datasets and .env."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

if sys.platform == "win32":
    import _winapi

ROOT = Path(__file__).resolve().parents[1]
SHARED_DIRS = ["runs", ".cache"]


def git(cwd: Path, args: list[str]) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result.stdout


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def link_dir(source: Path, link: Path) -> None:
    # A junction, because Windows allows symlinks only with extra privileges.
    if sys.platform == "win32":
        _winapi.CreateJunction(str(source), str(link))
    else:
        link.symlink_to(source, target_is_directory=True)


def require_main_checkout(root: Path) -> None:
    # In a worktree .git is a file. Linking to a worktree's links would tie the new one to it.
    if not (root / ".git").is_dir():
        raise SystemExit(f"{root} is a worktree; run this from the main checkout")


def add(root: Path, name: str, uv: list[str]) -> str:
    require_main_checkout(root)
    worktree = root / ".worktrees" / name
    git(root, ["worktree", "add", str(worktree), "-b", name, "main"])
    for shared in SHARED_DIRS:
        (root / shared).mkdir(exist_ok=True)
        link_dir(root / shared, worktree / shared)
    for tasks in sorted(root.glob("datasets/*/tasks")):
        dataset_dir = worktree / "datasets" / tasks.parent.name
        if dataset_dir.is_dir():
            link_dir(tasks, dataset_dir / "tasks")
    if (root / ".env").is_file():
        os.link(root / ".env", worktree / ".env")
    if subprocess.run([*uv, "sync"], cwd=worktree).returncode != 0:
        raise SystemExit(f"`uv sync` failed; the worktree is ready otherwise, run it again in {worktree}")
    return f"added {worktree} on branch {name}"


def remove(root: Path, name: str) -> str:
    require_main_checkout(root)
    worktree = root / ".worktrees" / name
    if not (worktree / ".git").is_file():
        raise SystemExit(f"{worktree} is not a worktree")
    changes = git(worktree, ["status", "--porcelain"])
    if changes:
        raise SystemExit(f"{worktree} has uncommitted changes:\n{changes.rstrip()}")
    unmerged = git(root, ["log", "--oneline", f"main..{name}"])
    if unmerged:
        raise SystemExit(f"branch {name} has commits that are not in main:\n{unmerged.rstrip()}")
    for shared in SHARED_DIRS:
        path = worktree / shared
        if path.is_dir() and not is_link(path) and any(path.iterdir()):
            raise SystemExit(f"{path} is a real folder, not a link; move its content to {root / shared} first")
    # Links go first: git leaves junctions behind, and a recursive delete of the rest could follow them into main.
    for path in [*(worktree / shared for shared in SHARED_DIRS), *worktree.glob("datasets/*/tasks")]:
        if is_link(path):
            path.unlink()
    git(root, ["worktree", "remove", str(worktree)])
    git(root, ["branch", "-d", name])
    return f"removed {worktree} and branch {name}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["add", "remove"])
    parser.add_argument("name", help="worktree folder in .worktrees/ and branch name")
    args = parser.parse_args()
    print(add(ROOT, args.name, ["uv"]) if args.action == "add" else remove(ROOT, args.name))


if __name__ == "__main__":
    main()
