import asyncio
import json
import shutil
from types import SimpleNamespace

import pytest

from evalharness.agents.pi import (
    CAPTURE_COMMAND,
    REMOTE_EXT_ROOT,
    RUNTIME_SETUP,
    ConfiguredPi,
    output_limit_stops,
)
from evalharness.harbor import extension_payloads
from evalharness.profile import load_profile


class FakeEnvironment:
    """Records what the agent would do inside the container."""

    default_user = None

    def __init__(self):
        self.commands: list[str] = []
        self.uploads: list[tuple[str, str]] = []

    async def exec(self, command, user=None, env=None, cwd=None, timeout_sec=None):
        self.commands.append(command)
        return SimpleNamespace(return_code=0, stdout="", stderr="")

    async def upload_file(self, source, target):
        self.uploads.append((str(source), target))

    async def upload_dir(self, source, target):
        self.uploads.append((str(source), target))


@pytest.fixture
def agent(tmp_path, profile_dir, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    profile = load_profile(profile_dir / "profile.yaml")
    return ConfiguredPi(
        logs_dir=tmp_path / "logs",
        model_name=profile.model,
        extensions=extension_payloads(profile),
        extra_args=["--no-session-title"],
        reasoning_effort="medium",
    )


def test_harbor_accepts_extension_kwargs(agent):
    assert [e.name for e in agent.options.extensions] == ["plan-first", "multi", "budget"]


def test_configure_uploads_every_extension(agent):
    env = FakeEnvironment()
    asyncio.run(agent.configure(env))
    root = str(REMOTE_EXT_ROOT)
    assert agent._extension_entries == [
        f"{root}/plan-first/plan-first.ts",
        f"{root}/multi/index.ts",
        f"{root}/budget/plan-first.ts",
    ]
    assert [target for _, target in env.uploads] == [
        f"{root}/plan-first",
        f"{root}/multi",
        f"{root}/budget",
    ]  # never into /app

    flags = agent.build_cli_flags()
    assert "--thinking medium" in flags
    assert flags.count("--extension ") == 3
    assert flags.endswith("--no-session-title")


def test_configure_fails_on_missing_extension(agent, profile_dir):
    shutil.rmtree(profile_dir / "extensions" / "plan-first")
    with pytest.raises(FileNotFoundError, match="Extension not found"):
        asyncio.run(agent.configure(FakeEnvironment()))


class RuntimeEnvironment(FakeEnvironment):
    def __init__(self, return_code=0, stdout=""):
        super().__init__()
        self.result = SimpleNamespace(return_code=return_code, stdout=stdout, stderr="pi: command not found")

    async def exec(self, command, user=None, env=None, cwd=None, timeout_sec=None):
        self.commands.append(command)
        return self.result


def runtime_agent(tmp_path, version="1.5.2"):
    return ConfiguredPi(logs_dir=tmp_path / "logs", model_name="anthropic/claude-sonnet-5-5", version=version)


def test_install_uses_the_mounted_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    env = RuntimeEnvironment(stdout="1.5.2\n")
    asyncio.run(runtime_agent(tmp_path).install(env))
    assert len(env.commands) == 1 and env.commands[0].endswith(RUNTIME_SETUP)  # no nvm, npm or apt
    assert "/opt/pi-runtime/$libc/bin" in RUNTIME_SETUP and "nvm.sh" in RUNTIME_SETUP


def test_install_fails_without_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    with pytest.raises(RuntimeError, match="evalharness runtime build 1.5.2"):
        asyncio.run(runtime_agent(tmp_path).install(RuntimeEnvironment(return_code=127)))


def test_install_fails_on_version_mismatch(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    with pytest.raises(RuntimeError, match="version '1.4.0'"):
        asyncio.run(runtime_agent(tmp_path).install(RuntimeEnvironment(stdout="1.4.0\n")))


def test_patch_capture_reports_git_failures():
    assert "safe.directory" in CAPTURE_COMMAND
    assert "model.patch.log" in CAPTURE_COMMAND
    assert 'cd "$repo" || exit 1' in CAPTURE_COMMAND


def models_json(tmp_path, monkeypatch, **options):
    monkeypatch.setenv("CUSTOM_KEY", "sk-test")
    agent = ConfiguredPi(
        logs_dir=tmp_path / "logs",
        model_name="openai/glm",
        base_url="https://llm.example/v1",
        model_api_key_name="CUSTOM_KEY",
        model_api="openai-completions",
        **options,
    )
    return agent._build_custom_models_json(agent.model_connection, "glm")


def test_endpoint_limits_reach_pis_model_definition(tmp_path, monkeypatch):
    models = models_json(tmp_path, monkeypatch, context_window=1048576, max_tokens=65536)
    (model,) = models["providers"]["harbor-endpoint"]["models"]
    assert model == {"id": "glm", "contextWindow": 1048576, "maxTokens": 65536}


def test_thinking_budget_names_vllms_field_for_pi(tmp_path, monkeypatch):
    models = models_json(tmp_path, monkeypatch, reasoning_effort="max", thinking_budget=True)
    (model,) = models["providers"]["harbor-endpoint"]["models"]
    assert model["compat"] == {"thinkingTokenBudgetField": "thinking_token_budget"}
    assert model["reasoning"] is True


def test_without_limits_pi_keeps_its_defaults(tmp_path, monkeypatch):
    models = models_json(tmp_path, monkeypatch)
    assert models["providers"]["harbor-endpoint"]["models"] == [{"id": "glm"}]


def test_output_limit_stops_describe_each_cut_off_reply(tmp_path):
    def reply(stop, *blocks, output=10):
        content = [{"type": b} for b in blocks]
        return {"type": "message", "message": {"role": "assistant", "stopReason": stop, "content": content, "usage": {"output": output}}}

    lines = [
        {"type": "session"},
        {"type": "message", "message": {"role": "user", "content": "task"}},
        reply("length", "thinking", "toolCall", output=500),
        reply("toolUse", "toolCall"),
        reply("length", "thinking", output=16384),
    ]
    (tmp_path / "s.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\nnot json\n")

    assert output_limit_stops(tmp_path) == [
        "reply 1/3, 500 output tokens (thinking+toolCall); its tool calls were failed and the run continued",
        "reply 3/3, 16384 output tokens (thinking only); no tool call, so Pi ended the run here",
    ]
    assert output_limit_stops(tmp_path / "missing") == []
