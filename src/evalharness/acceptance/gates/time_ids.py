"""ACC-8 Time-dependent test ids: a duration or timestamp in a graded id that neither test patch nor repo holds."""

# Fails: the P2P id `suite > builds the bundle (1532ms)`: the duration changes every run, so the id is never
# found again. `suite > retries after 500ms` passes when `500ms` is in the test patch or the repo.

import re

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason

# A duration or a date anywhere in the id; a text the test patch or the repo holds is stable, so only flags.
PATTERNS = (
    re.compile(r"(?<![\w.])(\d+(?:\.\d+)?\s?m?s)\b"),
    re.compile(r"(\d{4}-\d\d-\d\d)"),
)


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    probe = evidence.probe
    if probe is None:
        return []
    found = []
    for test_id in task.graded_ids:
        if any(text not in task.test.text and text not in probe.found for text in time_texts(test_id)):
            found.append(Reason("review", f"Time-dependent id (ACC-8): {test_id}"))
    return found


def time_texts(test_id: str) -> list[str]:
    """The durations and timestamps a test id holds."""
    texts = []
    for pattern in PATTERNS:
        texts += [m.group(1) for m in pattern.finditer(test_id)]
    return texts


def all_time_texts(task: AcceptanceTask) -> list[str]:
    """ACC-7: what the no-op run's probe looks for in the base repo."""
    texts: set[str] = set()
    for test_id in task.graded_ids:
        texts.update(time_texts(test_id))
    return sorted(texts)
