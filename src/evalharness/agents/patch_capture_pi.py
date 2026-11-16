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

class PatchCapturingPi(ConfiguredPi):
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
