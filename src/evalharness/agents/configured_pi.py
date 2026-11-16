"""Harbor's Pi agent plus user-configured extensions.

Harbor's built-in ``Pi`` only passes its own internal extensions (max-turns,
MCP adapter). This subclass adds the local extensions from an agent profile:

* ``install()`` - no install: Node + Pi come from the host runtime mounted at ``/opt/pi-runtime``
  (``evalharness runtime build``); fails if it's missing or the wrong version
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

from evalharness.core.pi_runtime import MOUNT_TARGET

IMPORT_PATH = "evalharness.agents.configured_pi:ConfiguredPi"
REMOTE_EXT_ROOT = PurePosixPath("/opt/evalharness/pi-ext")

# Harbor runs Pi as `. ~/.nvm/nvm.sh; pi ...`, so that file puts the runtime first on PATH, like nvm would.
RUNTIME_SETUP = (
    # Harbor runs commands with pipefail, so a missing pi fails the pipe below.
    "if ldd --version 2>&1 | grep -qi musl || [ -f /etc/alpine-release ]; then libc=musl; else libc=glibc; fi; "
    f'bin={MOUNT_TARGET}/$libc/bin; export PATH="$bin:$PATH" && pi --version | tail -n 1 && '
    'mkdir -p "$HOME/.nvm" && '
    "printf 'export PATH=%s:$PATH\\n' \"$bin\" > \"$HOME/.nvm/nvm.sh\""
)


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
    async def install(self, environment: BaseEnvironment) -> None:
        if self.mcp_servers:
            raise RuntimeError("MCP servers aren't supported with the mounted Pi runtime")
        try:
            result = await self.exec_as_agent(environment, command=RUNTIME_SETUP)
        except RuntimeError as exc:
            raise RuntimeError(
                f"Pi runtime not usable at {MOUNT_TARGET} (build it with `evalharness runtime build "
                f"{self._version}` and mount it): {exc}"
            ) from exc
        installed = self.parse_version(result.stdout or "")
        if self._version and installed != self._version:
            raise RuntimeError(f"Mounted Pi runtime is version {installed!r}, the profile wants {self._version!r}")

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
