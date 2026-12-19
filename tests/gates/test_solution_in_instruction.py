"""Tests for the ACC-12 gate (solution in the instruction)."""

from gate_helpers import diff, evidence, make_task, texts

from evalharness.acceptance.gates import solution_in_instruction

TOTAL = "const total = items.reduce((a, b) => a + b, 0);"
FORMAT = "return formatCurrency(total, options.locale);"
CACHE = "cache.set(key, computeTotals(items, options));"


def flags(added: tuple[str, ...], instruction: str) -> list[str]:
    task = make_task(gold_patch=diff("src/a.js", added=added), instruction=instruction)
    return texts(solution_in_instruction.reasons(task, evidence()))


def test_solution_in_instruction_edge_cases() -> None:
    """Gate edge cases (ACC-12): exactly half the long lines is flagged, a third isn't; short lines never count."""
    assert flags((TOTAL, FORMAT), f"Use:\n    {TOTAL}") == ["Solution in the instruction (ACC-12)"]
    assert flags((TOTAL, FORMAT, CACHE), f"Use:\n{TOTAL}") == []
    assert flags(("return x;", "x += 1;"), "Use `return x;` and `x += 1;`.") == []
