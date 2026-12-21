"""A task's verdict from every gate's reasons (ACC-3)."""

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason, ReasonVerdict, TaskResult, Verdict
from evalharness.acceptance.gates import embedded_media, gold, image, language_scope, nop, task_files, trial_errors

# ACC-3: every gate, in the order its reasons are listed: what the task files show, then what the pull and the
# trials show, in the order they run (gold, no-op).
GATES = (
    task_files.reasons,
    embedded_media.reasons,
    language_scope.reasons,
    image.reasons,
    gold.reasons,
    nop.reasons,
    trial_errors.reasons,
)
# ACC-3: the first of these a task has a reason for is its verdict; without any, `pass`.
PRECEDENCE: tuple[ReasonVerdict, ...] = ("drop", "undecided")


def judge(task: AcceptanceTask, evidence: Evidence) -> TaskResult:
    """ACC-3: the first of drop and undecided the task has a reason for is its verdict, else pass; the line keeps
    that verdict's reasons."""
    reasons: list[Reason] = []
    for gate in GATES:
        reasons += gate(task, evidence)
    verdict: Verdict = "pass"
    for candidate in PRECEDENCE:
        if any(r.verdict == candidate for r in reasons):
            verdict = candidate
            break
    return TaskResult(
        task=task.id,
        verdict=verdict,
        reasons=tuple(r.text for r in reasons if r.verdict == verdict),
        pull_error=evidence.pull_error,
        trials=evidence.trials,
        head=evidence.head,
        regraded=False,
    )
