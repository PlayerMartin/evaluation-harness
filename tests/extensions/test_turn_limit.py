from pathlib import Path

from setup_helper import make_setup

import evalharness
from evalharness.pi_agent_dir import build_agent_dir, check_extensions

TURN_LIMIT = Path(evalharness.__file__).parent / "extensions" / "turn_limit"


def test_turn_limit(tmp_path: Path) -> None:
    """AGENT-10: the built-in turn limit is listed like any extension -> copied as is, 100 turns, one last-turn notice
    after turn 99 that never forces a turn, no other prompt text; Rate limited: error replies are not counted.
    Turn limit / Done before the limit run in real Pi only (manual smoke test)."""
    setup = make_setup([TURN_LIMIT])
    check_extensions(setup, ())
    dest = tmp_path / "pi-agent"
    build_agent_dir(setup, dest)
    source = (dest / "extensions" / "turn_limit" / "index.ts").read_text(encoding="utf-8")
    assert source == (TURN_LIMIT / "pi-extension" / "index.ts").read_text(encoding="utf-8")
    assert "const MAX_TURNS = 100;" in source and "ctx.abort()" in source
    assert 'stopReason === "error"' in source  # Rate limited: a failed request is no turn
    assert "turns === MAX_TURNS - 1" in source and source.count('type: "custom_message"') == 1
    assert "continue:" not in source  # Done before the limit: the notice forces no turn
    assert "systemPrompt" not in source and "sendMessage" not in source
