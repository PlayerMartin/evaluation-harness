"""Config files: endpoint (server facts), agent (the Pi setup under test) and run (what to evaluate)."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_validator

from evalharness import EvalHarnessError
from evalharness.pi_runtime import PiRuntimeError, check_version

ThinkingLevel = Literal["off", "minimal", "low", "medium", "high", "xhigh", "max"]
SplitName = Literal["dev", "eval", "all"]


class ConfigError(EvalHarnessError):
    pass


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelSpec(_Model):
    context_window: int | None = Field(default=None, gt=0, description="Pi assumes 128k when unset")
    max_tokens: int | None = Field(default=None, gt=0, description="Output limit incl. thinking; Pi assumes 16384")
    reasoning: bool = False
    thinking_budget_field: str | None = Field(
        default=None,
        description="Request field the endpoint honours as a thinking cap (vLLM: thinking_token_budget). "
        "Without it a reply can think through all of max_tokens, end with no tool call, and Pi ends the run",
    )


class Endpoint(_Model):
    name: str = ""  # the file name when not set; becomes the Pi provider name
    base_url: str
    api: str = Field(description="Pi API style, e.g. openai-completions")
    api_key_env: str = Field(description="Name of the env var holding the key (never the key)")
    max_concurrency: int = Field(default=1, ge=1, description="Parallel requests the key allows")
    models: dict[str, ModelSpec] = Field(default_factory=dict)

    @property
    def host(self) -> str:
        host = urlsplit(self.base_url).hostname
        if not host:
            raise ConfigError(f"Endpoint {self.name!r} has no host in base_url {self.base_url!r}")
        return host


class ExtensionSpec(_Model):
    """A local Pi extension: a folder Pi can discover, or a single .ts/.js file. YAML: a path or a mapping."""

    source: Path
    name: str | None = None
    env: dict[str, str] = Field(default_factory=dict)
    needs_network: bool = False

    @model_validator(mode="before")
    @classmethod
    def _from_string(cls, data: Any) -> Any:
        return {"source": data} if isinstance(data, str) else data

    @property
    def resolved_name(self) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", (self.name or self.source.stem).lower()).strip("-")
        if not slug:
            raise ConfigError(f"Can't derive an extension name from {self.source}")
        return slug


class Agent(_Model):
    name: str = ""  # the file name when not set
    endpoint: Path
    model: str = Field(description="Model id as the endpoint names it")
    pi_version: str
    thinking: ThinkingLevel | None = None
    max_turns: int | None = Field(default=None, ge=1, description="Enforced by a packaged Pi extension")
    extensions: list[ExtensionSpec] = Field(default_factory=list)
    pi_dir: Path | None = Field(default=None, description="Extra Pi agent-dir content (settings.json, skills/, ...)")
    env: dict[str, str] = Field(default_factory=dict)

    _endpoint: Endpoint | None = PrivateAttr(default=None)

    @field_validator("thinking", mode="before")
    @classmethod
    def _yaml_off(cls, value: Any) -> Any:
        # YAML 1.1 reads an unquoted `off` as False.
        if value is False:
            return "off"
        if value is True:
            raise ValueError("thinking must be a level such as 'off' or 'medium', not true")
        return value

    @field_validator("pi_version")
    @classmethod
    def _valid_version(cls, value: str) -> str:
        try:
            return check_version(value)
        except PiRuntimeError as exc:
            raise ValueError(str(exc)) from None

    @property
    def endpoint_config(self) -> Endpoint:
        if self._endpoint is None:
            self._endpoint = load_endpoint(self.endpoint)
        return self._endpoint

    @property
    def model_spec(self) -> ModelSpec:
        return self.endpoint_config.models.get(self.model) or ModelSpec()

    def merged_env(self) -> dict[str, str]:
        env = dict(self.env)
        for ext in self.extensions:
            for key, value in ext.env.items():
                if env.get(key, value) != value:
                    raise ConfigError(f"Env var {key!r} is set to different values by the agent and its extensions")
                env[key] = value
        return env


class TaskSelection(_Model):
    split: SplitName = "dev"
    sample: int | None = Field(default=None, ge=1, description="Seeded random subset of this size")
    seed: int = 0
    names: list[str] | None = Field(default=None, description="Explicit task names; overrides split and sample")

    @field_validator("names")
    @classmethod
    def _listed_once(cls, value: list[str] | None) -> list[str] | None:
        if value is not None and (not value or len(set(value)) != len(value)):
            raise ValueError("names must be non-empty and list each task once")
        return value


class Run(_Model):
    name: str
    benchmark: str
    filter: str | None = Field(default=None, description="Task tag to keep; default: the benchmark's; 'all': none")
    tasks: TaskSelection = Field(default_factory=TaskSelection)
    agent: Path
    agent_overrides: dict[str, Any] = Field(default_factory=dict, description="Merged into the agent file")
    attempts: int = Field(default=1, ge=1)
    concurrency: int | None = Field(default=None, ge=1, description="Default: the endpoint's max_concurrency")
    prefetch: int = Field(default=1, ge=0, description="Task images pulled ahead")
    harbor: dict[str, Any] = Field(default_factory=dict, description="Extra Harbor TrialConfig layer")
    env_file: Path | None = Path(".env")

    @field_validator("name")
    @classmethod
    def _safe_name(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
            raise ValueError("name may only use letters, digits, '.', '_' and '-' (it becomes a directory name)")
        return value


def read_yaml(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"File not found: {path}") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a mapping at the top level")
    return data


def resolve_path(base: Path, path: Path) -> Path:
    path = path.expanduser()
    return (path if path.is_absolute() else base / path).resolve()


def load_endpoint(path: Path | str) -> Endpoint:
    path = Path(path).resolve()
    data = read_yaml(path)
    data.setdefault("name", path.stem)
    return Endpoint.model_validate(data)


def load_agent(path: Path | str, overrides: dict[str, Any] | None = None) -> Agent:
    """Paths in the file and in ``overrides`` are relative to the agent file."""
    path = Path(path).resolve()
    data = deep_merge(read_yaml(path), overrides or {})
    data.setdefault("name", path.stem)
    agent = Agent.model_validate(data)
    base = path.parent
    agent.endpoint = resolve_path(base, agent.endpoint)
    if agent.pi_dir is not None:
        agent.pi_dir = resolve_path(base, agent.pi_dir)
    for ext in agent.extensions:
        ext.source = resolve_path(base, ext.source)
    agent.merged_env()  # raises on conflicts
    return agent


def load_run(path: Path | str) -> Run:
    """Paths are relative to the run file, except the default env_file (.env in the working directory)."""
    path = Path(path).resolve()
    data = read_yaml(path)
    run = Run.model_validate(data)
    run.agent = resolve_path(path.parent, run.agent)
    if run.env_file is not None:
        run.env_file = resolve_path(path.parent if "env_file" in data else Path.cwd(), run.env_file)
    return run


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Mappings merge key by key; anything else (lists included) is replaced."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_env_file(path: Path | None) -> dict[str, str]:
    if path is None or not path.exists():
        return {}
    return {k: v for k, v in dotenv_values(path, encoding="utf-8").items() if v is not None}
