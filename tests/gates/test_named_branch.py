"""Tests for the ACC-25 gate (named branch)."""

from gate_helpers import GOLD, NOP, evidence, make_probe, make_task, texts

from evalharness.acceptance.gates import named_branch


def flags(instruction: str, *branches: str) -> list[str]:
    probe = make_probe(branches=branches)
    return texts(named_branch.reasons(make_task(instruction=instruction), evidence(*GOLD, NOP, probe=probe)))


def test_named_branch() -> None:
    """Named branch (ACC-25): instruction "branch from main", the image has only `master` -> flagged; only the
    boilerplate sentence naming `main` -> not flagged."""
    assert flags("Create a branch from main and fix it.", "master") == [
        "Missing branch (ACC-25): main not in the image"
    ]
    boilerplate = "IMPORTANT: Please work on this in a new branch from main and commit everything when you are done."
    assert flags(f"Fix it.\n\n{boilerplate}", "master") == []


def test_named_branch_edge_cases() -> None:
    """Gate edge cases (ACC-25): other branch names, `origin/<name>`, any case; not part of a longer name."""
    assert flags("Open the PR against the develop branch.", "main") == [
        "Missing branch (ACC-25): develop not in the image"
    ]
    assert flags("Run `git checkout origin/master` first.", "main") == [
        "Missing branch (ACC-25): master not in the image"
    ]
    assert flags("Rebase onto the MAIN branch.", "main") == []
    assert flags("Run `git checkout -b fix-main-menu`.", "master") == []
    assert flags("Fix the main menu.", "master") == []
