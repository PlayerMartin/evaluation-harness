"""Remove Harbor's leftover Docker containers and networks (they use up subnet pools) and, optionally, task images."""

import argparse
import re
import subprocess
from pathlib import Path

# Docker command as a parameter so it can be substituted, per AGENTS.md
DOCKER = ["docker"]
# Harbor names its Compose projects "<trial_name>__env" (agent) and "<trial_name>__verifier__<x>" (verifier).
HARBOR_PROJECT = re.compile(r"(__env|__verifier__.+)$")
# environment.delete removes only images Harbor built, so pulled task images pile up (one per task, GBs each).
# Removing one that a later attempt needs costs only time: Harbor's "docker compose up" pulls it again.
TASK_IMAGES_FILE = Path(__file__).with_name("task_images.txt")


def docker_lines(docker: list[str], args: list[str]) -> list[str]:
    result = subprocess.run([*docker, *args], capture_output=True, text=True, encoding="utf-8", check=True)
    return result.stdout.splitlines()


def docker_succeeds(docker: list[str], args: list[str]) -> bool:
    return subprocess.run([*docker, *args], capture_output=True).returncode == 0


def remove_containers(docker: list[str], remove_running: bool) -> str:
    listing = docker_lines(
        docker,
        [
            "ps",
            "-a",
            "--filter",
            "label=com.docker.compose.project",
            "--format",
            '{{.ID}} {{.Label "com.docker.compose.project"}} {{.State}}',
        ],
    )
    containers = []
    for line in listing:
        container_id, project, state = line.split()
        if not HARBOR_PROJECT.search(project):
            continue
        if state == "running" and not remove_running:
            continue
        containers.append(container_id)
    if containers:
        subprocess.run([*docker, "rm", "--force", *containers], capture_output=True, check=True)
    return f"removed {len(containers)} containers"


def remove_networks(docker: list[str]) -> str:
    listing = docker_lines(
        docker,
        [
            "network",
            "ls",
            "--filter",
            "label=com.docker.compose.project",
            "--format",
            '{{.Name}} {{.Label "com.docker.compose.project"}}',
        ],
    )
    removed = 0
    in_use = 0
    for line in listing:
        name, project = line.split()
        if not HARBOR_PROJECT.search(project):
            continue
        # A network that a running attempt still uses cannot be removed; that is expected during a run.
        if docker_succeeds(docker, ["network", "rm", name]):
            removed += 1
        else:
            in_use += 1
    return f"removed {removed} networks, kept {in_use} in use"


def task_image_patterns(path: Path) -> list[str]:
    """Docker reference filters, one per non-comment line."""
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    return [line for line in lines if line and not line.startswith("#")]


def remove_task_images(docker: list[str], patterns: list[str]) -> str:
    removed = 0
    in_use = 0
    for pattern in patterns:
        listing = docker_lines(
            docker, ["images", "--filter", f"reference={pattern}", "--format", "{{.Repository}} {{.Tag}} {{.ID}}"]
        )
        for line in listing:
            repository, tag, image_id = line.split()
            # Images pulled by digest only (e.g. ProMax, SWE-rebench) have no tag, and Docker may list no digest
            # for them, so they go by ID.
            image = f"{repository}:{tag}" if tag != "<none>" else image_id
            # Without --force, docker refuses to remove an image any container, running or stopped, still uses.
            if docker_succeeds(docker, ["rmi", image]):
                removed += 1
            else:
                in_use += 1
    return f"removed {removed} task images, kept {in_use} in use"


def cleanup(docker: list[str], remove_running: bool, remove_images: bool) -> list[str]:
    """One summary line per removal step."""
    lines = [remove_containers(docker, remove_running), remove_networks(docker)]
    if remove_images:
        lines.append(remove_task_images(docker, task_image_patterns(TASK_IMAGES_FILE)))
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Remove stopped Harbor containers and every Harbor network nothing uses; safe during a run. "
        "During a run, repeat it beside the run with scripts/cleanup_docker_loop.py."
    )
    parser.add_argument(
        "--running",
        action="store_true",
        help="also stop and remove running Harbor containers; only when no run is active",
    )
    parser.add_argument(
        "--images",
        action="store_true",
        help="also remove every task image listed in task_images.txt that no container uses; safe during a run",
    )
    args = parser.parse_args()
    for line in cleanup(DOCKER, remove_running=args.running, remove_images=args.images):
        print(line)


if __name__ == "__main__":
    main()
