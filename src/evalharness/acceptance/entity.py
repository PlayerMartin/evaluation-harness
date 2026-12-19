"""Acceptance's entities: a task and its patches, the evidence its trials left, its reasons and verdict (ACC)."""

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

# ACC-30: how a trial ended after its tries.
Outcome = Literal["reward", "verifier timeout", "healthcheck", "infrastructure"]
# ACC-3: the verdict a gate's reason calls for, and a task's verdict.
ReasonVerdict = Literal["drop", "undecided", "review"]
Verdict = Literal["pass", "drop", "undecided", "review"]

GOLD_RUNS = 4  # ACC-6: online; one more offline
# ACC-3: the first of these a task has a reason for is its verdict; without any, `pass`.
PRECEDENCE: tuple[ReasonVerdict, ...] = ("drop", "undecided", "review")
# ACC-22, ACC-24: package managers rewrite these on most installs.
LOCKFILES = ("package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb")


@dataclass(frozen=True)
class PatchFile:
    """One file a git diff changes."""

    path: str
    new: bool
    added: tuple[str, ...]
    removed: tuple[str, ...]

    @property
    def name(self) -> str:
        return self.path.split("/")[-1]

    @property
    def is_lockfile(self) -> bool:
        return self.name in LOCKFILES


@dataclass(frozen=True)
class Patch:
    """A git diff: its text, and each file it changes."""

    text: str
    files: tuple[PatchFile, ...]

    @property
    def added(self) -> list[str]:
        """The `+` lines without the `+++` header, of every file."""
        lines = []
        for f in self.files:
            lines += f.added
        return lines

    @property
    def removed(self) -> list[str]:
        """The `-` lines without the `---` header, of every file."""
        lines = []
        for f in self.files:
            lines += f.removed
        return lines

    @property
    def paths(self) -> set[str]:
        return {f.path for f in self.files}


@dataclass(frozen=True)
class AcceptanceTask:
    """A task as acceptance sees it: the facts its benchmark's spec names (ACC-26)."""

    id: str
    benchmark: str
    dir: Path
    repo_dir: str
    repo: str
    base_commit: str
    image: str
    f2p: tuple[str, ...]
    p2p: tuple[str, ...]
    gold: Patch
    test: Patch
    instruction: str
    verifier_timeout_sec: float
    verifier_offline: bool

    @property
    def graded_ids(self) -> tuple[str, ...]:
        return (*self.f2p, *self.p2p)


@dataclass(frozen=True)
class Commands:
    """The external commands a run calls; parameters, so tests can substitute fakes."""

    harbor: list[str]
    docker: list[str]
    environ: dict[str, str]

    @property
    def harbor_env(self) -> dict[str, str]:
        # Harbor reads task files without an encoding; on Windows only UTF-8 mode reads them right (facts/harbor.md).
        return {**self.environ, "PYTHONUTF8": "1"}


@dataclass(frozen=True)
class AcceptanceDataset:
    """The dataset a run judges, read and checked before the first trial (ACC-28, ACC-31, ACC-14)."""

    benchmark: str
    dir: Path
    tasks: tuple[AcceptanceTask, ...]
    reviewed: dict[str, str]  # ACC-31: task id -> why a manual review kept it
    duplicates: dict[str, list[str]]  # ACC-14: task id -> the other tasks it duplicates


@dataclass(frozen=True)
class Probe:
    """ACC-7: what the no-op run's solve.sh printed."""

    head: str
    status: tuple[str, ...]
    branches: tuple[str, ...]
    glibc: str
    found: tuple[str, ...]  # ACC-8 texts the base repo holds
    searched: tuple[str, ...]  # ACC-8 texts it looked for; a probe from before this field has none

    @property
    def is_glibc(self) -> bool:
        return self.glibc.startswith("glibc")

    def is_at(self, base_commit: str) -> bool:
        """ACC-5: some tasks give the base as an abbreviated hash; 7 characters is git's shortest abbreviation."""
        return len(base_commit) >= 7 and self.head.lower().startswith(base_commit.lower())


@dataclass(frozen=True)
class Trial:
    """One trial's result after its tries (ACC-30)."""

    name: str  # `<kind>-<n>`: gold-1..4, nop-1, offline-1
    outcome: Outcome
    reward: float | None
    error: str
    dir: Path
    verifier_seconds: float | None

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
    """What the gates judge a task by besides its files: lint, its duplicates, the image pull and the trials, which
    end early (ACC-28)."""

    lint_findings: tuple[str, ...]  # ACC-4
    duplicates: tuple[str, ...]  # ACC-14: the other tasks it duplicates
    pull_error: str | None  # ACC-5: None once pulled
    trials: tuple[Trial, ...]
    # ACC-7, ACC-18: read only when the no-op run failed, as it should.
    probe: Probe | None
    nop_results: dict[str, bool] | None  # None: no per-test results

    @property
    def nop(self) -> Trial | None:
        nop = self.trials_of("nop")
        return nop[0] if nop else None

    def trials_of(self, kind: str) -> list[Trial]:
        return [t for t in self.trials if t.kind == kind]


@dataclass(frozen=True)
class Reason:
    """One gate's finding, with the verdict it calls for (ACC-3)."""

    verdict: ReasonVerdict
    text: str


@dataclass(frozen=True)
class TaskResult:
    """One line of acceptance.jsonl: a task's verdict, reasons and evidence (ACC-15, ACC-31, ACC-32)."""

    task: str
    verdict: Verdict
    reasons: tuple[str, ...]
    reviewed: str | None  # ACC-31: why a manual review kept the task
    reviewed_reasons: tuple[str, ...]  # ACC-31: the review reasons that no longer count
    pull_error: str | None
    trials: tuple[Trial, ...]
    probe: Probe | None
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
        if self.probe is not None:
            line["probe"] = asdict(self.probe)
        if self.reviewed is not None:
            line["reviewed"] = {"reason": self.reviewed, "reasons": list(self.reviewed_reasons)}
        if self.regraded:
            line["regraded"] = True
        return line
