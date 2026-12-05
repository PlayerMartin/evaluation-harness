import asyncio
from types import SimpleNamespace

import pytest
from helpers import reply, write_session

from evalharness.pi_agent import PATH_SETUP, REMOTE_AGENT_DIR, PiAgent


class FakeEnvironment:
    """Records what the agent would do inside the container."""

    default_user = None

    def __init__(self, stdout="1.5.2\n", return_code=0):
        self.commands: list[tuple[str, dict | None]] = []
        self.uploads: list[tuple[str, str]] = []
        self.result = SimpleNamespace(return_code=return_code, stdout=stdout, stderr="pi: command not found")

    async def exec(self, command, user=None, env=None, cwd=None, timeout_sec=None):
        self.commands.append((command, env))
        return self.result

    async def upload_dir(self, source, target):
        self.uploads.append((str(source), target))


def make_agent(tmp_path, **kwargs):
    options = {
        "agent_dir": str(tmp_path / "pi-agent"),
        "provider": "ep",
        "model": "glm",
        "thinking": "high",
        "api_key_env": "TEST_API_KEY",
        "version": "1.5.2",
        "pi_env": {"BUDGET_USD": "2"},
    } | kwargs
    (tmp_path / "pi-agent").mkdir(exist_ok=True)
    return PiAgent(logs_dir=tmp_path / "logs", **options)


def test_install_uses_the_mounted_runtime(tmp_path):
    env = FakeEnvironment()
    asyncio.run(make_agent(tmp_path).install(env))
    ((command, _),) = env.commands
    assert PATH_SETUP in command and "/opt/pi-runtime/$libc/bin" in command
    assert "npm" not in command and "nvm" not in command


def test_install_fails_without_runtime_or_on_version_mismatch(tmp_path):
    with pytest.raises(RuntimeError, match="evalharness runtime build 1.5.2"):
        asyncio.run(make_agent(tmp_path).install(FakeEnvironment(return_code=127)))
    with pytest.raises(RuntimeError, match="version '1.4.0'"):
        asyncio.run(make_agent(tmp_path).install(FakeEnvironment(stdout="1.4.0\n")))


def test_configure_uploads_a_writable_copy_of_the_agent_dir(tmp_path):
    env = FakeEnvironment()
    asyncio.run(make_agent(tmp_path).configure(env))
    assert env.uploads == [(str(tmp_path / "pi-agent"), str(REMOTE_AGENT_DIR))]
    assert "chmod -R a+rwX" in env.commands[-1][0]


def test_run_command_and_environment(tmp_path):
    env = FakeEnvironment()
    asyncio.run(make_agent(tmp_path).run("Fix it's bug", env, SimpleNamespace()))
    ((command, pi_env),) = env.commands
    assert (
        "pi --print --mode json --session-dir /logs/agent/pi/sessions --provider ep --model glm --thinking high"
        in command
    )
    assert "'Fix it'\"'\"'s bug'" in command  # shell-quoted
    assert "> /logs/agent/pi.txt" in command
    assert pi_env == {
        "BUDGET_USD": "2",
        "PI_CODING_AGENT_DIR": str(REMOTE_AGENT_DIR),
        "EVALHARNESS_TURN_LIMIT_MARKER": "/logs/agent/turn-limit-hit",
        "TEST_API_KEY": "sk-test",
    }


def test_missing_api_key_fails_the_run(tmp_path, monkeypatch):
    monkeypatch.delenv("TEST_API_KEY")
    with pytest.raises(RuntimeError, match="TEST_API_KEY"):
        asyncio.run(make_agent(tmp_path).run("x", FakeEnvironment(), SimpleNamespace()))


def test_post_run_records_tokens_and_how_the_run_ended(tmp_path):
    agent = make_agent(tmp_path)
    write_session(
        tmp_path / "logs" / "pi" / "sessions", [reply("toolUse", "toolCall"), reply("aborted", error="aborted")]
    )
    (tmp_path / "logs" / "turn-limit-hit").write_text("2")
    context = SimpleNamespace(metadata=None)
    agent.populate_context_post_run(context)
    assert (context.n_input_tokens, context.n_cache_tokens, context.n_output_tokens) == (200, 40, 20)
    assert context.metadata == {
        "turns": 2,
        "ended_by": "aborted",
        "turn_limit_hit": True,
        "error_replies": 0,
        "last_error": None,
        "output_limit_stops": 0,
    }
