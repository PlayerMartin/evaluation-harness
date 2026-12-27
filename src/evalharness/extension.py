"""What a built-in extension can add to EvalHarness outside the container (AGENT-19)."""

import argparse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from evalharness.run_setup import Setup


@dataclass(frozen=True)
class Extension:
    """Every hook is optional. A new kind of hook is a new field here plus its one call in the base code."""

    name: str  # its folder's name
    # Needs something prepared before a run, so a setup must also set `agent.features.<name>: true` (SETUP-11).
    needs_preparation: bool = False
    # Adds a command to the parser; the command's function is its default `run_command`.
    add_command: "Callable[[argparse._SubParsersAction], None] | None" = None
    # (setup, task ids of the split, docker command): raises EvalHarnessError if something is missing.
    check_run: Callable[[Setup, list[str], list[str]], None] | None = None
    # (task id): the extra mounts of the task's trials, as in Harbor's trial config.
    mounts: Callable[[str], list[dict[str, object]]] | None = None
    # (attempt dir): runs after Harbor has ended.
    after_attempt: Callable[[Path], None] | None = None


def used_extensions(setup: Setup, extensions: tuple[Extension, ...]) -> list[Extension]:
    """By name, not path: in a resumed run the setup's relative paths point elsewhere (EXEC-11)."""
    names = {path.name for path in setup.agent.extensions}
    return [e for e in extensions if e.name in names]
