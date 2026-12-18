"""Tests for the shared start checks and patch collect every benchmark adapter uses (PREP-16; DSW-5, SBL, SRB)."""

import subprocess
from pathlib import Path

import pytest
from git_bash import git_bash

from evalharness.benchmarks.deepswe import adapter as deepswe
from evalharness.benchmarks.shared import EXCLUDE_UNTRACKED, GIT_IDENTITY, RECORD_START, collect_patch, start_checks
from evalharness.benchmarks.swe_bench_live_multilang import adapter as swe_bench_live_multilang
from evalharness.benchmarks.swe_rebench_07_2026 import adapter as swe_rebench_07_2026

BASE = "0123456789abcdef0123456789abcdef01234567"


def test_history_checked_at_start() -> None:
    """PREP-16: every adapter's healthcheck runs the start checks against its base, before it records anything
    newer than the base."""
    assert start_checks(BASE) == f"test \"$(git -c safe.directory='*' rev-list --all --not {BASE} --count)\" = 0"
    healthchecks = [
        deepswe.healthcheck(BASE),
        swe_rebench_07_2026.healthcheck(BASE),
        swe_bench_live_multilang.healthcheck(BASE),
    ]
    for command in healthchecks:
        assert start_checks(BASE) in command
        if "refs/start" in command:
            assert command.index(start_checks(BASE)) < command.index("refs/start")


def run_bash(command: str, cwd: Path) -> None:
    subprocess.run([str(git_bash()), "-c", command], cwd=cwd, check=True, capture_output=True)


@pytest.mark.skipif(git_bash() is None, reason="needs bash (Git Bash on Windows)")
def test_collect_reaches_verifier(tmp_path: Path) -> None:
    """The collect hook (DSW-5, SBL, SRB): every kind of agent change (a commit, an unstaged edit, a new file, a
    deleted file) is in model.patch, which applied to the start state gives the agent's final tree; files untracked
    at the start are not in it. Real git, no Docker."""
    repo = tmp_path / "repo"
    repo.mkdir()
    run_bash(
        "git init -q && echo a > a.txt && echo b > b.txt && echo c > c.txt && git add -A && "
        "git -c user.name=t -c user.email=t@t commit -qm base && echo shipped > shipped.log",
        repo,
    )
    run_bash(f"{GIT_IDENTITY} && {EXCLUDE_UNTRACKED} && {RECORD_START}", repo)
    run_bash("echo a2 > a.txt && git commit -qam fix && echo b2 > b.txt && echo new > new.txt && rm c.txt", repo)
    artifacts = (tmp_path / "artifacts").as_posix()
    run_bash(collect_patch("refs/start").replace("/logs/artifacts", artifacts), repo)
    patch = (tmp_path / "artifacts" / "model.patch").read_text(encoding="utf-8")
    assert "shipped.log" not in patch
    fresh = tmp_path / "fresh"
    run_bash(
        f"git clone -q '{repo.as_posix()}' '{fresh.as_posix()}' && cd '{fresh.as_posix()}' && "
        f"git checkout -q HEAD~1 && git apply '{artifacts}/model.patch'",
        tmp_path,
    )
    files = {p.name: p.read_text(encoding="utf-8") for p in fresh.iterdir() if p.is_file()}
    assert files == {"a.txt": "a2\n", "b.txt": "b2\n", "new.txt": "new\n"}
    # Every adapter's hook is this tested command, run in its repo.
    assert deepswe.collect_command(BASE).endswith(collect_patch(BASE))
    assert swe_bench_live_multilang.collect_command().endswith(collect_patch("refs/start"))
    assert swe_rebench_07_2026.collect_command() == collect_patch("refs/start")
