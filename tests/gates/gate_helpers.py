"""Builders for the gate tests: a task, a patch, trials and their evidence (specs/08-acceptance-gates.md)."""

from pathlib import Path

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Outcome, Probe, Reason, Trial
from evalharness.acceptance.shared import parse_patch

BASE = "a" * 40
F2P = ("suite > fixes the bug",)
P2P = ("suite > keeps working",)


def diff(path: str, added: tuple[str, ...] = (), removed: tuple[str, ...] = (), new: bool = False) -> str:
    """A git diff of one file: its removed lines, then its added ones."""
    header = f"diff --git a/{path} b/{path}\n" + ("new file mode 100644\n" if new else "")
    header += f"--- {'/dev/null' if new else 'a/' + path}\n+++ b/{path}\n"
    hunk = f"@@ -{1 if removed else 0},{len(removed)} +1,{len(added)} @@\n"
    return header + hunk + "".join(f"-{line}\n" for line in removed) + "".join(f"+{line}\n" for line in added)


GOLD_PATCH = diff("src/lib.js", added=("const x = 2;",), removed=("const x = 1;",))
TEST_PATCH = diff("test/lib.test.js", added=("it('fixes the bug', () => {});",))


def make_task(gold_patch: str = GOLD_PATCH, test_patch: str = TEST_PATCH, **fields: object) -> AcceptanceTask:
    values: dict[str, object] = {
        "id": "t",
        "benchmark": "swe-bench-live-multilang",
        "dir": Path("t"),
        "repo_dir": "/testbed",
        "repo": "org/r",
        "base_commit": BASE,
        "image": "img",
        "f2p": F2P,
        "p2p": P2P,
        "gold": parse_patch(gold_patch),
        "test": parse_patch(test_patch),
        "instruction": "Fix the bug.",
        "verifier_timeout_sec": 3000.0,
        "verifier_offline": False,
    }
    return AcceptanceTask(**(values | fields))  # pyright: ignore[reportArgumentType]


def trial(
    name: str, reward: float | None = 1.0, outcome: Outcome = "reward", error: str = "", seconds: float | None = None
) -> Trial:
    return Trial(name=name, outcome=outcome, reward=reward, error=error, dir=Path(name), verifier_seconds=seconds)


GOLD = tuple(trial(f"gold-{n}") for n in range(1, 5))
NOP = trial("nop-1", 0.0)


def make_probe(
    head: str = BASE,
    status: tuple[str, ...] = (),
    branches: tuple[str, ...] = (),
    glibc: str = "glibc 2.36",
    found: tuple[str, ...] = (),
    searched: tuple[str, ...] = (),
) -> Probe:
    return Probe(head=head, status=status, branches=branches, glibc=glibc, found=found, searched=searched)


def evidence(
    *trials: Trial,
    probe: Probe | None = None,
    nop_results: dict[str, bool] | None = None,
    pull_error: str | None = None,
    lint_findings: tuple[str, ...] = (),
    duplicates: tuple[str, ...] = (),
) -> Evidence:
    return Evidence(
        lint_findings=lint_findings,
        duplicates=duplicates,
        pull_error=pull_error,
        trials=trials,
        probe=probe,
        nop_results=nop_results,
    )


def texts(reasons: list[Reason]) -> list[str]:
    return [r.text for r in reasons]
