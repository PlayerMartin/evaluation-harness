"""Acceptance's Docker calls: the image pull (ACC-5) and the cleanup after a task (ACC-28)."""

import subprocess

PULL_TRIES = 3  # ACC-5


def pull(docker: list[str], image: str) -> str | None:
    """ACC-5: None once pulled, else the last try's error."""
    error = ""
    for _ in range(PULL_TRIES):
        result = subprocess.run(
            [*docker, "pull", image],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode == 0:
            return None
        error = (result.stderr or result.stdout).strip()[-300:]
    return error


def remove_images(docker: list[str], image: str) -> None:
    """ACC-28: task images are GBs each; Harbor removes the images it built, not the pulled ones or the cache."""
    for command in (["image", "rm", "--force", image], ["builder", "prune", "--force"]):
        subprocess.run([*docker, *command], capture_output=True, check=False)
