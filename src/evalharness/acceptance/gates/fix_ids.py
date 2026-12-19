"""ACC-20 Ids defined by the fix: a string the gold patch adds names an F2P test, in no test patch or instruction."""

# Fails:
#   gold patch:  export const title = "Strict Mode";
#   test patch:  it(`${title} is on`, ...)   <- the test's name comes from the fix
#   graded test: "Strict Mode is on"
# The instruction never says "Strict Mode". An agent writing `title = "Strict"` gets a test named "Strict is on",
# so the grader can't find "Strict Mode is on" and counts it as failed, though the fix works.

import re

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason

CAPITAL_STRING = re.compile(r"""(['"])([A-Z][A-Za-z0-9_ .\-]{6,})\1""")


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    strings = {m.group(2) for m in CAPITAL_STRING.finditer("\n".join(task.gold.added))}
    defined = sorted(text for text in strings if fix_defined(text, task))
    if not defined:
        return []
    return [Reason("review", f"Ids defined by the fix (ACC-20): {', '.join(defined)}")]


def fix_defined(text: str, task: AcceptanceTask) -> bool:
    lowered = text.lower()
    return (
        any(text in test_id for test_id in task.f2p)
        and lowered not in task.test.text.lower()
        and lowered not in task.instruction.lower()
    )
