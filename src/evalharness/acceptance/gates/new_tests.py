"""ACC-19 New tests not graded: the test patch defines tests, but no F2P id holds any of their titles."""

# Fails: the test patch adds `it('rejects negative sizes', ...)`, but no F2P id contains `rejects negative sizes`,
# so the fix's own test is never graded.

import re

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason

# A suite's title counts: some runners name a test only by its suite. An escaped quote doesn't end a title.
TITLE = re.compile(r"""\b(?:describe|it|test)(?:\.(?:only|each|concurrent|skip))?\(\s*(['"`])((?:\\.|.)*?)\1""")
ESCAPE = re.compile(r"\\(.)")
ESCAPED = {"n": "\n", "t": "\t"}


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    raw_titles = [m.group(2) for m in TITLE.finditer("\n".join(task.test.added))]
    titles = {title_text(t) for t in raw_titles if "${" not in t and "%" not in t} - {""}
    graded_ids = "\n".join(task.f2p)
    if titles and not any(title in graded_ids for title in titles):
        return [Reason("review", "New tests not graded (ACC-19)")]
    return []


def title_text(literal: str) -> str:
    """A title literal as test ids show it: escapes decoded, ends trimmed."""
    return ESCAPE.sub(lambda m: ESCAPED.get(m.group(1), m.group(1)), literal).strip()
