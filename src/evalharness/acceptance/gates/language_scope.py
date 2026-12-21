"""ACC-33 Language scope: the gold patch changes a JS/TS file."""

# Fails: the gold patch changes only `docs/a.md` and `multiqc/report.py`: the reference solution is no JS/TS work.
# Passes: the gold patch changes `src/addon.c` beside `lib/index.js`.

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason

JS_TS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    if any(p.lower().endswith(JS_TS) for p in task.gold_paths):
        return []
    return [Reason("drop", "Language scope (ACC-33): the gold patch changes no JS/TS file")]
