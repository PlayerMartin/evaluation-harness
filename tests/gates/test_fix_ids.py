"""Tests for the ACC-20 gate (ids defined by the fix)."""

from gate_helpers import diff, evidence, make_task, texts

from evalharness.acceptance.gates import fix_ids

GOLD = diff("src/rules.ts", added=('export const title = "Strict Mode";',))
TEST = diff("test/rules.test.ts", added=("it(`${title} is on`, () => {});",))


def flags(
    gold_patch: str = GOLD,
    test_patch: str = TEST,
    f2p: tuple[str, ...] = ("Strict Mode is on",),
    instruction: str = "Fix it.",
) -> list[str]:
    task = make_task(gold_patch=gold_patch, test_patch=test_patch, f2p=f2p, instruction=instruction)
    return texts(fix_ids.reasons(task, evidence()))


def test_fix_ids_edge_cases() -> None:
    """Gate edge cases (ACC-20): a test name from the fix is flagged; not when the test patch or instruction gives it
    (any case), when it is too short, or when no F2P id holds it."""
    assert flags() == ["Ids defined by the fix (ACC-20): Strict Mode"]
    assert flags(test_patch=diff("test/rules.test.ts", added=("it('strict mode is on', () => {});",))) == []
    assert flags(instruction="Add a STRICT MODE rule.") == []
    assert (
        flags(gold_patch=diff("src/rules.ts", added=('export const title = "Strict";',)), f2p=("Strict is on",)) == []
    )
    assert flags(f2p=("other is on",)) == []
