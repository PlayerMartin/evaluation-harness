"""Finds a POSIX bash for tests that run real shell scripts."""

import shutil
from pathlib import Path


def git_bash() -> str | None:
    # On Windows, System32's bash.exe is WSL's; Git for Windows ships its own bash next to git.
    found = shutil.which("bash")
    if found and "system32" not in found.lower():
        return found
    git_exe = shutil.which("git")
    if git_exe is None:
        return None
    candidate = Path(git_exe).parents[1] / "usr" / "bin" / "bash.exe"
    return str(candidate) if candidate.exists() else None
