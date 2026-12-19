"""ACC-25 Named branch: every branch the instruction names exists in the no-op run's probe."""

# Fails: the instruction says "base your work on the develop branch", but the image has only `main`.

import re

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason

# Not part of a longer name such as `fix-main-menu`; `origin/main` names the branch.
PATTERNS = (
    re.compile(r"\b(?:branch|checkout|switch)\b[^.\n]{0,40}?(?<![\w-])(main|master|develop|trunk)(?![\w-])", re.I),
    re.compile(r"(?<![\w-])(main|master|develop|trunk)\s+branch\b", re.IGNORECASE),
)
# DeepSWE ends each of its instructions with it; the task does not depend on the branch it names.
BOILERPLATE = "IMPORTANT: Please work on this in a new branch from main and commit everything when you are done."


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    if evidence.probe is None:
        return []
    missing = sorted(set(named_branches(task.instruction)) - set(evidence.probe.branches))
    if not missing:
        return []
    return [Reason("review", f"Missing branch (ACC-25): {', '.join(missing)} not in the image")]


def named_branches(instruction: str) -> list[str]:
    names: set[str] = set()
    text = instruction.replace(BOILERPLATE, "")
    for pattern in PATTERNS:
        names.update(m.group(1).lower() for m in pattern.finditer(text))
    return sorted(names)
