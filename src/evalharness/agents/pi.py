"""Harbor's Pi agent, run from the mounted Pi runtime with the profile's extensions."""

from __future__ import annotations

import json
import shlex
from pathlib import Path, PurePosixPath
from typing import override

from harbor.agents.installed.pi import _CUSTOM_PROVIDER, Pi, PiOptions
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from pydantic import BaseModel, ConfigDict, Field

from evalharness.pi_runtime import MOUNT_TARGET

CONFIGURED_PI = "evalharness.agents.pi:ConfiguredPi"
REMOTE_EXT_ROOT = PurePosixPath("/opt/evalharness/pi-ext")

# Harbor runs Pi as `. ~/.nvm/nvm.sh; pi ...`, so that file puts the runtime first on PATH, like nvm would.
RUNTIME_SETUP = (
    # Harbor runs commands with pipefail, so a missing pi fails the pipe below.
    "if ldd --version 2>&1 | grep -qi musl || [ -f /etc/alpine-release ]; then libc=musl; else libc=glibc; fi; "
    f'bin={MOUNT_TARGET}/$libc/bin; export PATH="$bin:$PATH" && pi --version | tail -n 1 && '
    'mkdir -p "$HOME/.nvm" && '
    'printf \'export PATH=%s:$PATH\\n\' "$bin" > "$HOME/.nvm/nvm.sh"'
)


class ExtensionPayload(BaseModel):
    """Serializable form of an extension, passed from the runner via agent kwargs."""

    model_config = ConfigDict(extra="forbid")

    name: str
    host_path: str
    entries: list[str] = Field(min_length=1, description="Entry points relative to remote_dir")

    @property
    def remote_dir(self) -> PurePosixPath:
        return REMOTE_EXT_ROOT / self.name


class ConfiguredPiOptions(PiOptions):
    extensions: list[ExtensionPayload] = Field(default_factory=list)
    extra_args: list[str] = Field(default_factory=list)
    context_window: int | None = Field(default=None, gt=0)
    max_tokens: int | None = Field(default=None, gt=0)
    thinking_budget: bool = False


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
        await self.exec_as_root(environment, command=f"mkdir -p {root} && chmod 777 {root}")

        entries: list[str] = []
        for ext in self.options.extensions:
            if not Path(ext.host_path).is_dir():
                raise FileNotFoundError(f"Extension not found: {ext.host_path} ({ext.name!r})")
            await environment.upload_dir(ext.host_path, str(ext.remote_dir))
            entries += [str(ext.remote_dir / e) for e in ext.entries]

        self._extension_entries = entries
        self.logger.info(f"Pi extensions: {entries}")

    @override
    def _build_custom_models_json(self, access, model_id):
        # Pi would otherwise assume a 128k context and 16384 output tokens, which a reasoning model can spend on thinking alone.
        models_json = super()._build_custom_models_json(access, model_id)
        if models_json is not None:
            limits = {"contextWindow": self.options.context_window, "maxTokens": self.options.max_tokens}
            for model in models_json["providers"][_CUSTOM_PROVIDER]["models"]:
                model |= {k: v for k, v in limits.items() if v is not None}
                if self.options.thinking_budget:
                    # Tells Pi the endpoint's name for the thinking cap (vLLM's). Without it a reply that thinks
                    # through all of maxTokens ends with no tool call, and Pi ends the run.
                    model["compat"] = {"thinkingTokenBudgetField": "thinking_token_budget"}
        return models_json

    @override
    def populate_context_post_run(self, context: AgentContext) -> None:
        super().populate_context_post_run(context)
        # Runs inside Harbor after the agent finishes, so these errors land in the trial's trial.log and the job log.
        stops = output_limit_stops(self.logs_dir / "pi" / "sessions")
        for stop in stops:
            self.logger.error(f"Pi reply cut off by the output token limit: {stop}")
        if stops:
            context.metadata = (context.metadata or {}) | {"output_limit_stops": len(stops)}

    @override
    def build_cli_flags(self) -> str:
        parts = [super().build_cli_flags()]
        parts += [f"--extension {shlex.quote(p)}" for p in self._extension_entries]
        parts += [shlex.quote(a) for a in self.options.extra_args]
        return " ".join(p for p in parts if p)


def output_limit_stops(session_dir: Path) -> list[str]:
    """One description per assistant reply in the latest Pi session that ended with stopReason "length"."""
    sessions = sorted(session_dir.glob("*.jsonl"), key=lambda p: (p.stat().st_mtime_ns, p.name))
    if not sessions:
        return []
    replies = []
    for line in sessions[-1].read_text(errors="replace").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        message = entry.get("message") if isinstance(entry, dict) else None
        if isinstance(message, dict) and message.get("role") == "assistant":
            replies.append(message)

    stops = []
    for index, reply in enumerate(replies, start=1):
        if reply.get("stopReason") != "length":
            continue
        kinds = {block.get("type") for block in reply.get("content") or [] if isinstance(block, dict)}
        tokens = (reply.get("usage") or {}).get("output")
        if "toolCall" in kinds:
            outcome = "its tool calls were failed and the run continued"
        elif index == len(replies):
            outcome = "no tool call, so Pi ended the run here"
        else:
            outcome = "no tool call"
        content = "thinking only" if kinds <= {"thinking"} else "+".join(sorted(k for k in kinds if k))
        stops.append(f"reply {index}/{len(replies)}, {tokens} output tokens ({content}); {outcome}")
    return stops


PATCH_CAPTURING_PI = "evalharness.agents.pi:PatchCapturingPi"
PATCH_FILE = "model.patch"

# `git add -A` + `diff --cached` also captures new files; `reset` puts the index back.
# Runs as root on a repo the image may own as another user, hence safe.directory. git's errors go to
# model.patch.log, so an empty patch from a failed capture can be told apart from a real empty one.
GIT = "git -c safe.directory='*'"
CAPTURE_LOG = f"/logs/agent/{PATCH_FILE}.log"
REPO_CANDIDATES = "/app /testbed /repos/*"  # /repos/<lib>: SWE-Opt images
CAPTURE_COMMAND = (
    "mkdir -p /logs/agent; repo=; "
    f"for d in {REPO_CANDIDATES}; do "
    f'repo=$({GIT} -C "$d" rev-parse --show-toplevel 2>/dev/null) && break; done; '
    f'[ -n "$repo" ] || {{ echo "no git repo in {REPO_CANDIDATES}" > {CAPTURE_LOG}; exit 1; }}; '
    f'cd "$repo" || exit 1; '
    f"{{ {GIT} add -A && {GIT} diff --cached --binary > /logs/agent/{PATCH_FILE}; status=$?; "
    f"{GIT} reset -q; }} 2> {CAPTURE_LOG}; "
    f"wc -c < /logs/agent/{PATCH_FILE}; exit $status"
)


class PatchCapturingPi(ConfiguredPi):
    @override
    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        try:
            await super().run(instruction, environment, context)
        finally:
            await self.capture_patch(environment)

    async def capture_patch(self, environment: BaseEnvironment) -> None:
        try:
            result = await environment.exec(command=CAPTURE_COMMAND, user="root", timeout_sec=300)
            if result.return_code != 0:
                self.logger.warning(f"patch capture failed (exit {result.return_code}); see agent/{PATCH_FILE}.log")
            self.logger.info(f"{PATCH_FILE} bytes: {(result.stdout or '').strip()}")
        except Exception as exc:  # noqa: BLE001 - never mask the trial outcome
            self.logger.warning(f"patch capture failed: {exc}")
