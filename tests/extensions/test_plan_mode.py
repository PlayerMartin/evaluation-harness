from pathlib import Path

from setup_helper import make_setup

import evalharness
from evalharness.pi_agent_dir import build_agent_dir, check_extensions

PLAN_MODE = Path(evalharness.__file__).parent / "extensions" / "plan_mode"


def test_plan_mode(tmp_path: Path) -> None:
    """PLAN-1..4, 6: the built-in plan mode is listed like any extension -> copied as is; 40 planning turns, `edit`
    and `write` refused while planning, the tool list never changed, changes put back after a bash call, the plan saved
    in the attempt's agent dir, only Node's own modules imported.
    The scenarios run in real Pi only (manual smoke test)."""
    setup = make_setup([PLAN_MODE])
    check_extensions(setup, ())
    dest = tmp_path / "pi-agent"
    build_agent_dir(setup, dest)
    source = (dest / "extensions" / "plan_mode" / "index.ts").read_text(encoding="utf-8")
    assert source == (PLAN_MODE / "pi-extension" / "index.ts").read_text(encoding="utf-8")
    assert "const PLAN_TURNS = 40;" in source and 'name: "submit_plan"' in source
    assert 'required: ["requirements", "steps", "test"]' in source
    assert "block: true, reason: EDIT_REFUSED" in source and "block: true, reason: PLAN_REFUSED" in source
    assert "setActiveTools" not in source and "restore(tree, index)" in source  # PLAN-1: the prompt cache is kept
    assert "{ recursive: true, force: true }" in source and 'stopReason === "length"' in source
    assert 'LOGS_DIR = "/logs/agent"' in source and 'join(LOGS_DIR, "plan.md")' in source
    assert source.count("import ") == source.count('from "node:')  # AGENT-9
