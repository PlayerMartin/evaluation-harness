"""Builders for the gate tests: a task, trials and their evidence (specs/08-acceptance-gates.md)."""

from pathlib import Path

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Outcome, Reason, Trial

BASE = "a" * 40


def make_task(**fields: object) -> AcceptanceTask:
    values: dict[str, object] = {
        "id": "t",
        "benchmark": "swe-bench-live-multilang",
        "dir": Path("t"),
        "repo_dir": "/testbed",
        "base_commit": BASE,
        "image": "img",
        "gold_paths": ("src/lib.js",),
        "test_paths": ("test/lib.test.js",),
        "instruction": "Fix the bug.",
    }
    return AcceptanceTask(**(values | fields))  # pyright: ignore[reportArgumentType]


def trial(name: str, reward: float | None = 1.0, outcome: Outcome = "reward", error: str = "") -> Trial:
    return Trial(name=name, outcome=outcome, reward=reward, error=error, dir=Path(name))


GOLD = tuple(trial(f"gold-{n}") for n in range(1, 5))
NOP = trial("nop-1", 0.0)


def evidence(
    *trials: Trial, head: str | None = None, pull_error: str | None = None, lint_findings: tuple[str, ...] = ()
) -> Evidence:
    return Evidence(lint_findings=lint_findings, pull_error=pull_error, trials=trials, head=head)


def texts(reasons: list[Reason]) -> list[str]:
    return [r.text for r in reasons]
