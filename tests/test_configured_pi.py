import asyncio
import shutil
from types import SimpleNamespace

import pytest

from evalharness.agents.configured_pi import REMOTE_EXT_ROOT, ConfiguredPi
from evalharness.core.harbor_job import extension_payloads
from evalharness.profiles import load_profile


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
