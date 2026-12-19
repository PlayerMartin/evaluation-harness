"""A task's verdict from every gate's reasons (ACC-3, ACC-31), and when its trials end early (ACC-28)."""

from evalharness.acceptance.entity import PRECEDENCE, AcceptanceTask, Evidence, Reason, TaskResult, Trial
from evalharness.acceptance.gates import (
    dependency_change,
    duplicates,
    embedded_media,
    fix_ids,
    gold,
    headroom,
    hidden_interface,
    image,
    labels,
    language_scope,
    named_branch,
    new_tests,
    nop,
    patch_scope,
    shipped_changes,
    snapshots,
    solution_in_instruction,
    task_files,
    time_ids,
    trial_errors,
)

# ACC-3: every gate, in the order its reasons are listed: what the task files show, then what the pull and the
# trials show, in the order they run (gold, no-op, offline).
GATES = (
    task_files.reasons,
    hidden_interface.reasons,
    embedded_media.reasons,
    solution_in_instruction.reasons,
    patch_scope.reasons,
    language_scope.reasons,
    new_tests.reasons,
    fix_ids.reasons,
    snapshots.reasons,
    dependency_change.reasons,
    duplicates.reasons,
    headroom.reasons,
    image.reasons,
    shipped_changes.reasons,
    named_branch.reasons,
    time_ids.reasons,
    labels.reasons,
    gold.reasons,
    nop.reasons,
    trial_errors.reasons,
)


def judge(task: AcceptanceTask, evidence: Evidence, reviewed: str | None) -> TaskResult:
    """ACC-3: every reason found is kept; the first of drop, undecided, review it has is the verdict, else pass."""
    reasons: list[Reason] = []
    for gate in GATES:
        reasons += gate(task, evidence)
    review = [r.text for r in reasons if r.verdict == "review"]
    # ACC-31: a task kept after a manual review has its review reasons accepted; they stay in its line.
    counted = [r for r in reasons if reviewed is None or r.verdict != "review"]
    counted = sorted(counted, key=lambda r: PRECEDENCE.index(r.verdict))
    return TaskResult(
        task=task.id,
        verdict=counted[0].verdict if counted else "pass",
        reasons=tuple(r.text for r in counted),
        reviewed=reviewed,
        reviewed_reasons=tuple(review) if reviewed is not None else (),
        pull_error=evidence.pull_error,
        trials=evidence.trials,
        probe=evidence.probe,
        regraded=False,
    )


def ends_runs(task: AcceptanceTask, trials: tuple[Trial, ...]) -> bool:
    """ACC-28: a drop, an undecided or a failed healthcheck ends the task's runs early."""
    evidence = Evidence(lint_findings=(), duplicates=(), pull_error=None, trials=trials, probe=None, nop_results=None)
    reasons = [*gold.reasons(task, evidence), *nop.reasons(task, evidence), *trial_errors.reasons(task, evidence)]
    return trials[-1].outcome == "healthcheck" or any(r.verdict in ("drop", "undecided") for r in reasons)
