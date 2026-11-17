"""The Harbor agent that runs the mounted Pi runtime with a host-built Pi agent dir."""

from __future__ import annotations

import os
import shlex
from pathlib import Path, PurePosixPath
from typing import override

from harbor.agents.installed.base import BaseInstalledAgent
from harbor.agents.options import InstalledAgentOptions
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from pydantic import Field

from evalharness import pi_session
from evalharness.pi_runtime import MOUNT_TARGET

PI_AGENT = "evalharness.pi_agent:PiAgent"

REMOTE_AGENT_DIR = PurePosixPath("/tmp/evalharness-pi-agent")
SESSIONS_DIR = PurePosixPath("/logs/agent/pi/sessions")
OUTPUT_FILE = PurePosixPath("/logs/agent/pi.txt")
TURN_LIMIT_MARKER = PurePosixPath("/logs/agent/turn-limit-hit")

# Official Node builds don't run on musl (Alpine), so the runtime has a variant per libc.
PATH_SETUP = (
    "if ldd --version 2>&1 | grep -qi musl || [ -f /etc/alpine-release ]; then libc=musl; else libc=glibc; fi; "
    f'export PATH="{MOUNT_TARGET}/$libc/bin:$PATH"'
)


class PiOptions(InstalledAgentOptions):
    agent_dir: str = Field(description="Host path of the built Pi agent dir")
    provider: str | None = None
    model: str | None = None
    thinking: str | None = None
    api_key_env: str | None = Field(default=None, description="Copied from the host environment into Pi's")
    pi_env: dict[str, str] = Field(default_factory=dict, description="Extra env for the Pi process")


class PiAgent(BaseInstalledAgent):
    options_model = PiOptions
    options: PiOptions  # pyright: ignore[reportIncompatibleVariableOverride]

    @staticmethod
    @override
    def name() -> str:
        return "evalharness-pi"

    @override
    def get_version_command(self) -> str | None:
        return f"{PATH_SETUP}; pi --version"

    @override
    async def install(self, environment: BaseEnvironment) -> None:
        try:
            result = await self.exec_as_agent(environment, command=f"{PATH_SETUP} && pi --version | tail -n 1")
        except RuntimeError as exc:
            raise RuntimeError(
                f"Pi runtime not usable at {MOUNT_TARGET} (build it with `evalharness runtime build "
                f"{self._version}` and mount it): {exc}"
            ) from exc
        installed = (result.stdout or "").strip().splitlines()[-1:] or [""]
        if self._version and installed[0].strip() != self._version:
            raise RuntimeError(f"Mounted Pi runtime is version {installed[0]!r}, the agent wants {self._version!r}")

    @override
    async def configure(self, environment: BaseEnvironment) -> None:
        if not Path(self.options.agent_dir).is_dir():
            raise FileNotFoundError(f"Pi agent dir not found: {self.options.agent_dir!r}")
        remote = shlex.quote(str(REMOTE_AGENT_DIR))
        await self.exec_as_root(environment, command=f"rm -rf {remote} && mkdir -p {remote}")
        await environment.upload_dir(self.options.agent_dir, str(REMOTE_AGENT_DIR))
        # Pi writes trust.json, auth.json and models-store.json into its agent dir, as whichever user runs it.
        await self.exec_as_root(environment, command=f"chmod -R a+rwX {remote}")

    def pi_env(self) -> dict[str, str]:
        env = dict(self.options.pi_env)
        env["PI_CODING_AGENT_DIR"] = str(REMOTE_AGENT_DIR)
        env["EVALHARNESS_TURN_LIMIT_MARKER"] = str(TURN_LIMIT_MARKER)
        key = self.options.api_key_env
        if key:
            if not os.environ.get(key):
                raise RuntimeError(f"API key env var {key} is not set in the environment Harbor runs in")
            env[key] = os.environ[key]
        return env

    def pi_command(self, instruction: str) -> str:
        parts = ["pi", "--print", "--mode", "json", "--session-dir", str(SESSIONS_DIR)]
        if self.options.provider:
            parts += ["--provider", self.options.provider]
        if self.options.model:
            parts += ["--model", self.options.model]
        if self.options.thinking:
            parts += ["--thinking", self.options.thinking]
        pi = " ".join(shlex.quote(p) for p in [*parts, instruction])
        return (
            f"{PATH_SETUP}; mkdir -p {shlex.quote(str(SESSIONS_DIR))} && "
            f'{pi} 2>&1 </dev/null | grep --line-buffered -v \'"type":"message_update"\' > {OUTPUT_FILE}'
        )

    @override
    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        await self.exec_as_agent(
            environment, command=self.pi_command(self.render_instruction(instruction)), env=self.pi_env()
        )

    @override
    def populate_context_post_run(self, context: AgentContext) -> None:
        # Runs inside Harbor after the agent finishes; these messages land in the trial's trial.log.
        summary = pi_session.summarize(pi_session.load(self.logs_dir / "pi" / "sessions"))
        context.n_input_tokens = summary.n_input_tokens
        context.n_cache_tokens = summary.n_cache_tokens
        context.n_output_tokens = summary.n_output_tokens
        for stop in summary.output_limit_stops:
            self.logger.error(f"Pi reply cut off by the output token limit: {stop}")
        if summary.ended_by == "error":
            self.logger.error(f"Pi's last model call failed, so the run ended early: {summary.last_error}")
        context.metadata = (context.metadata or {}) | {
            "turns": summary.turns,
            "ended_by": summary.ended_by,
            "turn_limit_hit": (self.logs_dir / TURN_LIMIT_MARKER.name).is_file(),
            "error_replies": summary.error_replies,
            "last_error": summary.last_error,
            "output_limit_stops": len(summary.output_limit_stops),
        }
