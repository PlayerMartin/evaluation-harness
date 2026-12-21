"""Tests for the ACC-4 gate (valid task files)."""

from gate_helpers import evidence, make_task, texts

from evalharness.acceptance.gates import task_files


def test_task_files_edge_cases() -> None:
    """Gate edge cases (ACC-4): every lint finding is its own drop reason; no finding, no reason."""
    findings = ("shared-verifier: runs in the agent's container", "agent-image-test-leak: copies tests/")
    assert texts(task_files.reasons(make_task(), evidence(lint_findings=findings))) == [
        "Invalid task files (ACC-4): shared-verifier: runs in the agent's container",
        "Invalid task files (ACC-4): agent-image-test-leak: copies tests/",
    ]
    assert texts(task_files.reasons(make_task(), evidence())) == []
