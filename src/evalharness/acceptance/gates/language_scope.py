"""ACC-33 Language scope: the gold or test patch changes code in another programming language than JS/TS."""

# Fails: the gold patch fixes `multiqc/report.py` and the graded test is `tests/test_sample_renaming.py`: a Python task
# in a TS/JS benchmark.

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason

# Source files of the languages whose projects reach the JS/TS benchmarks; shell, config, data and docs aren't code
# that measures another language.
OTHER_LANGUAGES = (
    ".py",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".scala",
    ".rb",
    ".php",
    ".c",
    ".h",
    ".cc",
    ".cpp",
    ".hpp",
    ".cs",
    ".swift",
    ".dart",
    ".ex",
    ".exs",
    ".lua",
    ".zig",
)


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    other = sorted({p for p in (*task.gold.paths, *task.test.paths) if p.lower().endswith(OTHER_LANGUAGES)})
    if not other:
        return []
    return [Reason("review", f"Language scope (ACC-33): {', '.join(other)}")]
