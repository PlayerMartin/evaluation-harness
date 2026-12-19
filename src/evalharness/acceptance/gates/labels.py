"""ACC-18 Test results agree with the labels: in the no-op run every F2P test fails and every P2P test passes."""

# Fails: the F2P test `parser > handles empty input` already passes in the no-op run, so it tests nothing the
# fix adds; or a P2P test fails there, so it is mislabelled or flaky.

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    if evidence.nop is None or not evidence.nop.failed:
        return []
    results = evidence.nop_results
    if results is None:
        return [Reason("review", "Wrong labels (ACC-18): no per-test results in the no-op run")]
    found = [f"Wrong labels (ACC-18): F2P passes without the fix: {t}" for t in task.f2p if results[f"f2p:{t}"]]
    found += [f"Wrong labels (ACC-18): P2P fails without the fix: {t}" for t in task.p2p if not results[f"p2p:{t}"]]
    return [Reason("review", text) for text in found]
