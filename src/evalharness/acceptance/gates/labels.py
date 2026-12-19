"""ACC-18 Test results agree with the labels: in the no-op run every F2P test fails and every P2P test passes."""

# Fails: a P2P test fails in the no-op run, so it is mislabelled or flaky. Or no F2P test that fails there comes
# from the test patch: of the F2P ids, `parser > handles empty input` passes without the fix and `env > reads HOME`
# fails for another reason, so the grade rests on no test of the fix. An F2P test passing without the fix beside a
# failing test of the fix is harmless: the fix's test still has to pass.

import re

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason
from evalharness.acceptance.gates.new_tests import title_text

# How a test patch names its tests, in any framework: a string literal (`it('...')`, `testName: '...'`, `name: '...'`)
# or a declared name (`export const testFoo`); long enough not to occur in an unrelated id by chance.
LITERAL = re.compile(r"""(['"`])((?:\\.|.)*?)\1""")
DECLARED = re.compile(r"\b(?:const|let|var|function\*?|class)\s+([A-Za-z_$][\w$]*)")
MIN_MARKER = 8
# File names too common to tell a test file apart.
GENERIC_STEMS = ("index", "test", "tests", "spec", "specs", "main")


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    if evidence.nop is None or not evidence.nop.failed:
        return []
    results = evidence.nop_results
    if results is None:
        return [Reason("review", "Wrong labels (ACC-18): no per-test results in the no-op run")]
    found = []
    failing = [t for t in task.f2p if not results[f"f2p:{t}"]]
    if not any(from_test_patch(task, t) for t in failing):
        found += [f"Wrong labels (ACC-18): F2P passes without the fix: {t}" for t in task.f2p if results[f"f2p:{t}"]]
        found += [f"Wrong labels (ACC-18): F2P fails without the fix, not from the test patch: {t}" for t in failing]
    found += [f"Wrong labels (ACC-18): P2P fails without the fix: {t}" for t in task.p2p if not results[f"p2p:{t}"]]
    return [Reason("review", text) for text in found]


def from_test_patch(task: AcceptanceTask, test_id: str) -> bool:
    """Whether the id names a test the test patch adds or changes: by a title or name it adds, or its file's name."""
    added = "\n".join(task.test.added)
    markers = [title_text(m.group(2)) for m in LITERAL.finditer(added) if "${" not in m.group(2)]
    markers += [m.group(1) for m in DECLARED.finditer(added)]
    if any(len(m) >= MIN_MARKER and m.lower() in test_id.lower() for m in markers):
        return True
    return any(stem in squeezed(test_id) for stem in test_file_stems(task))


def test_file_stems(task: AcceptanceTask) -> list[str]:
    """The test patch's file names as ids hold them: `map-conflicts.tests.js` as `mapconflicts`."""
    stems = []
    for path in task.test.paths:
        stem = re.sub(r"[-_.](?:test|tests|spec|specs)$", "", path.rsplit("/", 1)[-1].split(".")[0])
        if len(stem) > 3 and stem.lower() not in GENERIC_STEMS:
            stems.append(squeezed(stem))
    return stems


def squeezed(text: str) -> str:
    """Lowercase without spaces, `-` and `_`, so `map-conflicts`, `mapConflicts` and `Map Conflicts` agree."""
    return re.sub(r"[\s_-]", "", text).lower()
