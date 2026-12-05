"""The Harbor agent: the mounted Pi runtime with the run's agent dir (specs/04-pi-agent.md)."""

import os
import shlex
from pathlib import PurePosixPath
from typing import override

from harbor.agents.installed.base import BaseInstalledAgent
from harbor.agents.options import InstalledAgentOptions
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

IMPORT_PATH = "evalharness.pi_agent:PiAgent"
RUNTIME_MOUNT = PurePosixPath("/opt/evalharness-pi")  # AGENT-2: .cache/pi-runtime/<version>/, read-only
# AGENT-2: Pi runs on the runtime's Node, never on the image's, which the agent's tools keep using.
PI = f"{RUNTIME_MOUNT}/bin/node {RUNTIME_MOUNT}/bin/pi"
AGENT_DIR = PurePosixPath("/tmp/evalharness-pi-agent")
# /logs/agent is the attempt's agent/ dir on the host.
SESSIONS_DIR = PurePosixPath("/logs/agent/sessions")
EXIT_CODE = PurePosixPath("/logs/agent/pi-exit-code")
STDERR = PurePosixPath("/logs/agent/pi-stderr.txt")


class PiOptions(InstalledAgentOptions):
    agent_dir: str
    api_key_env: str


class PiAgent(BaseInstalledAgent):
    options_model = PiOptions
    options: PiOptions  # pyright: ignore[reportIncompatibleVariableOverride]

    @staticmethod
    @override
    def name() -> str:
        return "evalharness-pi"

    @override
    async def install(self, environment: BaseEnvironment) -> None:
        # Fails agent setup (an environment error, EXEC-6) when the runtime mount doesn't work in this image.
        await self.exec_as_agent(environment, command=f"{PI} --version")

    @override
    async def configure(self, environment: BaseEnvironment) -> None:
        # AGENT-5: a writable copy per attempt; Pi writes state files into it, as whichever user runs it.
        await self.exec_as_root(environment, command=f"rm -rf {AGENT_DIR} && mkdir -p {AGENT_DIR}")
        await environment.upload_dir(self.options.agent_dir, str(AGENT_DIR))
        await self.exec_as_root(environment, command=f"chmod -R a+rwX {AGENT_DIR}")

    @override
    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        # AGENT-12: the instruction verbatim. AGENT-14: the session is the transcript, so stdout is dropped.
        # AGENT-10: json mode, because in text mode a turn-limit abort exits 1 instead of 0.
        # AGENT-15: the exit code is written only if Pi ends; when Harbor stops it (timeout) there is none.
        command = (
            f"mkdir -p {SESSIONS_DIR}; "
            f"{PI} --print --mode json --session-dir {SESSIONS_DIR} {shlex.quote(instruction)} "
            f"</dev/null >/dev/null 2>{STDERR}; "
            f"echo $? > {EXIT_CODE}"
        )
        # SETUP-7: the key exists only in this process's environment and the Pi process's.
        env = {"PI_CODING_AGENT_DIR": str(AGENT_DIR), self.options.api_key_env: os.environ[self.options.api_key_env]}
        await self.exec_as_agent(environment, command=command, env=env)
