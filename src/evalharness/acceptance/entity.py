"""Acceptance's entities: a task, the evidence its trials left, its reasons and verdict (ACC)."""

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

# ACC-30: how a trial ended after its tries.
Outcome = Literal["reward", "verifier timeout", "healthcheck", "infrastructure"]
# ACC-3: the verdict a gate's reason calls for, and a task's verdict.
ReasonVerdict = Literal["drop", "undecided"]
Verdict = Literal["pass", "drop", "undecided"]


@dataclass(frozen=True)
class AcceptanceTask:
    """A task as acceptance sees it: the facts its benchmark's spec names (ACC-26)."""

    id: str
    benchmark: str
    dir: Path
    repo_dir: str
    base_commit: str
    image: str
    gold_paths: tuple[str, ...]  # the files the gold patch changes
    test_paths: tuple[str, ...]  # the files the test patch changes
    instruction: str

    def is_at(self, head: str) -> bool:
        """ACC-5: some tasks give the base as an abbreviated hash; 7 characters is git's shortest abbreviation."""
        return len(self.base_commit) >= 7 and head.lower().startswith(self.base_commit.lower())


@dataclass(frozen=True)
class AcceptanceDataset:
    """The dataset a run judges, read and checked before the first trial (ACC-28)."""

    benchmark: str
    dir: Path
    tasks: tuple[AcceptanceTask, ...]


@dataclass(frozen=True)
class Trial:
    """One trial's result after its tries (ACC-30)."""

    name: str  # `<kind>-<n>`: gold-1..4, nop-1..4
    outcome: Outcome
    reward: float | None
    error: str
    dir: Path

    @property
    def kind(self) -> str:
        return self.name.rsplit("-", 1)[0]

    @property
    def passed(self) -> bool:
        return self.outcome == "reward" and self.reward == 1.0

    @property
    def failed(self) -> bool:
        return self.outcome == "reward" and self.reward != 1.0


@dataclass(frozen=True)
class Evidence:
    """What the gates judge a task by besides its files: lint, the image pull and the trials, which end early
    (ACC-28)."""

    lint_findings: tuple[str, ...]  # ACC-4
    pull_error: str | None  # ACC-5: None once pulled
    trials: tuple[Trial, ...]
    head: str | None  # ACC-5, ACC-7: the repo's HEAD the first no-op run printed, once it failed as it should

    def trials_of(self, kind: str) -> list[Trial]:
        return [t for t in self.trials if t.kind == kind]


@dataclass(frozen=True)
class Reason:
    """One gate's finding, with the verdict it calls for (ACC-3)."""

    verdict: ReasonVerdict
    text: str


@dataclass(frozen=True)
class TaskResult:
    """One line of acceptance.jsonl: a task's verdict, its reasons and evidence (ACC-15, ACC-32)."""

    task: str
    verdict: Verdict
    reasons: tuple[str, ...]
    pull_error: str | None
    trials: tuple[Trial, ...]
    head: str | None
    regraded: bool

    @property
    def finished(self) -> bool:
        """ACC-16: a resume checks only undecided tasks again."""
        return self.verdict != "undecided"

    def to_line(self) -> dict[str, object]:
        line: dict[str, object] = {"task": self.task, "verdict": self.verdict, "reasons": list(self.reasons)}
        line["trials"] = [asdict(t) | {"dir": str(t.dir)} for t in self.trials]
        if self.pull_error is not None:
            line["pull_error"] = self.pull_error
        if self.head is not None:
            line["head"] = self.head
        if self.regraded:
            line["regraded"] = True
        return line
