from pathlib import Path

from setup_helper import make_setup

import evalharness
from evalharness.pi_agent_dir import build_agent_dir, check_extensions

GOAL_EVALUATOR = Path(evalharness.__file__).parent / "extensions" / "goal_evaluator"


def test_goal_evaluator(tmp_path: Path) -> None:
    """GOAL-1..5: the built-in goal evaluator is listed like any extension -> copied with its session part; at most 3
    evaluations of 20 turns plus 2 for the verdict, at most 3 problems, its sessions apart from the agent's, both sides
    refused the harness's files, only Node's own modules imported.
    Not done / Nothing left behind / Harness files / Late verdict / No verdict run in real Pi only (manual smoke test)."""
    setup = make_setup([GOAL_EVALUATOR])
    check_extensions(setup, ())
    dest = tmp_path / "pi-agent"
    build_agent_dir(setup, dest)
    copied = dest / "extensions" / "goal_evaluator"
    source = (copied / "index.ts").read_text(encoding="utf-8")
    session = (copied / "evaluator_session.ts").read_text(encoding="utf-8")
    assert "const MAX_ROUNDS = 3;" in source and 'SESSIONS_DIR = "/logs/agent/evaluator"' in source
    assert "`change-${rounds}.diff`" in source and "`verdict-${rounds}.json`" in source
    assert "extensions/goal_evaluator/evaluator_session.ts" in source and '"--no-extensions"' in source
    assert "const MAX_TURNS = 20;" in session and "maxItems: 3" in session and 'name: "submit_verdict"' in session
    assert "const HALFWAY_TURNS = Math.floor(MAX_TURNS / 2);" in session
    assert "turns === MAX_TURNS - 1" in session and "const VERDICT_TURNS = 2;" in session  # GOAL-2
    assert 'turns >= MAX_TURNS && event.toolName !== "submit_verdict"' in session
    for text in (source, session):
        assert r"const PRIVATE = /\/logs\/agent|\/opt\/goal-evaluator/;" in text  # GOAL-3
        assert "PRIVATE.test(event.input.command ?? event.input.path" in text and "block: true" in text
        assert text.count("import ") == text.count('from "node:')  # AGENT-9
