"""Harbor's Pi agent plus user-configured extensions.

Harbor's built-in ``Pi`` only passes its own internal extensions (max-turns,
MCP adapter). This subclass adds the local extensions from an agent profile:

* ``configure()`` - uploads each extension folder, including its node_modules
* ``build_cli_flags()`` - appends ``--extension <path>`` for each entry point

Entry points are resolved and dependencies checked on the host when the
profile loads (``ExtensionSpec``); nothing is installed in the container. Extensions live in
``/opt/evalharness/pi-ext/<name>``, never inside the task repo, so they can't
show up in the agent's diff.

Loaded by Harbor via
``import_path: evalharness.agents.configured_pi:ConfiguredPi``.
"""

from __future__ import annotations

import shlex
from pathlib import Path, PurePosixPath
from typing import override

from harbor.agents.installed.pi import Pi, PiOptions
from harbor.environments.base import BaseEnvironment
from pydantic import BaseModel, ConfigDict, Field

IMPORT_PATH = "evalharness.agents.configured_pi:ConfiguredPi"
REMOTE_EXT_ROOT = PurePosixPath("/opt/evalharness/pi-ext")


class ExtensionPayload(BaseModel):
    """Serializable form of an extension, passed from the runner via agent kwargs."""

    model_config = ConfigDict(extra="forbid")

    name: str
    host_path: str
    entries: list[str] = Field(
        min_length=1, description="Entry points relative to remote_dir"
    )

    @property
    def remote_dir(self) -> PurePosixPath:
        return REMOTE_EXT_ROOT / self.name


class ConfiguredPiOptions(PiOptions):
    extensions: list[ExtensionPayload] = Field(default_factory=list)
    extra_args: list[str] = Field(default_factory=list)


class ConfiguredPi(Pi):
    options_model = ConfiguredPiOptions
    options: ConfiguredPiOptions  # pyright: ignore[reportIncompatibleVariableOverride]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._extension_entries: list[str] = []

    @override
    async def configure(self, environment: BaseEnvironment) -> None:
        await super().configure(environment)
        if not self.options.extensions:
            return
        root = shlex.quote(str(REMOTE_EXT_ROOT))
        await self.exec_as_root(
            environment, command=f"mkdir -p {root} && chmod 777 {root}"
        )

        entries: list[str] = []
        for ext in self.options.extensions:
            if not Path(ext.host_path).is_dir():
                raise FileNotFoundError(
                    f"Extension not found: {ext.host_path} ({ext.name!r})"
                )
            await environment.upload_dir(ext.host_path, str(ext.remote_dir))
            entries += [str(ext.remote_dir / e) for e in ext.entries]

        self._extension_entries = entries
        self.logger.info(f"Pi extensions: {entries}")

    @override
    def build_cli_flags(self) -> str:
        parts = [super().build_cli_flags()]
        parts += [f"--extension {shlex.quote(p)}" for p in self._extension_entries]
        parts += [shlex.quote(a) for a in self.options.extra_args]
        return " ".join(p for p in parts if p)
