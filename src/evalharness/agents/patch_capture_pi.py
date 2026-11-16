"""ConfiguredPi that saves the agent's git diff for re-grading in a fresh sandbox.

After the run, it writes the diff of the task repo (``/app``, or ``/testbed``) to
``/logs/agent/model.patch``. Harbor copies that file to ``<trial>/agent/model.patch``.
A benchmark's ``postprocess`` then applies the patch to a clean image and runs the
verifier there. That way nothing the agent did to its own sandbox (shimmed test runners,
edited dependencies, git hooks) can affect the score.

Loaded by Harbor via
``import_path: evalharness.agents.patch_capture_pi:PatchCapturingPi``.
"""

from __future__ import annotations

from typing import override

from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from evalharness.agents.configured_pi import ConfiguredPi

IMPORT_PATH = "evalharness.agents.patch_capture_pi:PatchCapturingPi"
PATCH_FILE = "model.patch"

# `git add -A` + `diff --cached` also captures new files; `reset` puts the index back.
CAPTURE_COMMAND = (
    "mkdir -p /logs/agent; "
    "repo=$(git -C /app rev-parse --show-toplevel 2>/dev/null"
    " || git -C /testbed rev-parse --show-toplevel 2>/dev/null || echo /app); "
    'cd "$repo" && git add -A 2>/dev/null; '
    f"git diff --cached --binary > /logs/agent/{PATCH_FILE} 2>/dev/null; "
    "git reset -q 2>/dev/null; "
    f"wc -c < /logs/agent/{PATCH_FILE}; true"
)

# Some task images are EOL Debian (buster/bullseye), where deb.debian.org returns 404.
# Point apt at archive.debian.org so installing the agent's system packages can still work.
APT_ARCHIVE_FALLBACK = (
    "sed -i -e 's|deb.debian.org/debian-security|archive.debian.org/debian-security|g' "
    "-e 's|security.debian.org|archive.debian.org|g' -e 's|deb.debian.org|archive.debian.org|g' "
    "-e '/buster-updates/d' -e '/bullseye-updates/d' /etc/apt/sources.list 2>/dev/null; "
    "echo 'Acquire::Check-Valid-Until \"false\";' > /etc/apt/apt.conf.d/99no-check-valid 2>/dev/null; "
    "apt-get -o Acquire::Check-Valid-Until=false update >/dev/null 2>&1; true"
)


class PatchCapturingPi(ConfiguredPi):
    @override
    async def install(self, environment: BaseEnvironment) -> None:
        try:
            await super().install(environment)
        except RuntimeError as exc:  # includes NonZeroAgentExitCodeError
            self.logger.warning(
                f"Pi install failed ({str(exc)[:120]}); retrying with archive.debian.org"
            )
            await self.exec_as_root(environment, command=APT_ARCHIVE_FALLBACK)
            await super().install(environment)

    @override
    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        try:
            await super().run(instruction, environment, context)
        finally:
            await self.capture_patch(environment)

    async def capture_patch(self, environment: BaseEnvironment) -> None:
        try:
            result = await environment.exec(
                command=CAPTURE_COMMAND, user="root", timeout_sec=300
            )
            self.logger.info(f"{PATCH_FILE} bytes: {(result.stdout or '').strip()}")
        except Exception as exc:  # noqa: BLE001 - never mask the trial outcome
            self.logger.warning(f"patch capture failed: {exc}")
