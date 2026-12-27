from pathlib import Path

from setup_helper import make_setup

import evalharness
from evalharness.pi_agent_dir import build_agent_dir, check_extensions

BASH_TIMEOUT = Path(evalharness.__file__).parent / "extensions" / "bash_timeout"


def test_bash_timeout(tmp_path: Path) -> None:
    """AGENT-17: the built-in bash timeout is listed like any extension -> copied as is; only a bash call without a
    timeout gets 600 s; no prompt text, no messages, no turns. Bash timeout runs in real Pi only (manual smoke test)."""
    setup = make_setup([BASH_TIMEOUT])
    check_extensions(setup, ())
    dest = tmp_path / "pi-agent"
    build_agent_dir(setup, dest)
    source = (dest / "extensions" / "bash_timeout" / "index.ts").read_text(encoding="utf-8")
    assert source == (BASH_TIMEOUT / "pi-extension" / "index.ts").read_text(encoding="utf-8")
    assert "const DEFAULT_TIMEOUT_SEC = 600;" in source and 'pi.on("tool_call"' in source
    assert 'toolName !== "bash"' in source and "timeout === undefined" in source
    assert "import " not in source and "sendMessage" not in source and "systemPrompt" not in source
