"""The run setup: one YAML file describing an experiment (specs/03-run-setup.md)."""

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlparse

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic_core import ErrorDetails

from evalharness import EvalHarnessError

SCHEMA = ConfigDict(extra="forbid", frozen=True)  # SETUP-3: an unknown key is an error

NonEmpty = Annotated[str, Field(min_length=1)]
Name = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]  # SETUP-5: safe as a directory name
# Strict: bool is an int in Python; `repetitions: yes` must not count as 1.
Count = Annotated[int, Field(strict=True, ge=1)]
# Kept a plain string (not HttpUrl) so Pi gets the URL exactly as written.
HttpUrl = Annotated[str, Field(pattern=r"^https?://[^/:?#]+")]


class Endpoint(BaseModel):
    model_config = SCHEMA
    base_url: HttpUrl
    api: NonEmpty
    api_key_env: NonEmpty

    @property
    def host(self) -> str:
        return urlparse(self.base_url).hostname or ""


class Model(BaseModel):
    model_config = SCHEMA
    id: NonEmpty
    context_window: Count
    max_tokens: Count
    # SETUP-8: the levels every cerit model accepts; deepseek-v4.1-flash rejects minimal and medium (HTTP 400).
    thinking: Literal["off", "low", "high", "xhigh", "max"]


class Agent(BaseModel):
    model_config = SCHEMA
    # SETUP-2: both optional, so the whole `agent` section may be left out
    extensions: tuple[Path, ...] = ()
    features: dict[str, Annotated[bool, Field(strict=True)]] = {}  # SETUP-11


class Setup(BaseModel):
    model_config = SCHEMA
    name: Name
    dataset: Name
    split: Literal["dev", "eval"]  # SETUP-6
    repetitions: Count
    concurrency: Count
    endpoint: Endpoint
    model: Model
    agent: Agent = Agent()


def load_setup(path: Path) -> Setup:
    """Read and validate a setup file; every problem is reported at once. Extensions: pi_agent_dir.check_extensions."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise EvalHarnessError(f"{path}: can't read the run setup ({exc})") from exc
    if not isinstance(data, dict):
        raise EvalHarnessError(f"{path}: the run setup must be a mapping of keys")
    try:
        setup = Setup.model_validate(data)
    except ValidationError as exc:
        problems = [problem(error) for error in exc.errors()]
        raise EvalHarnessError(f"{path}: invalid run setup:\n  " + "\n  ".join(problems)) from exc
    # SETUP-4: relative paths resolve against the setup file's directory (absolute paths stay as they are).
    extensions = tuple(path.parent / e for e in setup.agent.extensions)
    return setup.model_copy(update={"agent": setup.agent.model_copy(update={"extensions": extensions})})


def problem(error: ErrorDetails) -> str:
    key = ".".join(str(part) for part in error["loc"])
    return f"'{key}': {error['msg']}"


def read_api_key(api_key_env: str, env_file: Path, environ: Mapping[str, str] = os.environ) -> str:
    """SETUP-7: the real environment wins over `.env`; an empty value counts as unset."""
    file_values = dotenv_values(env_file) if env_file.is_file() else {}
    key = environ.get(api_key_env) or file_values.get(api_key_env)
    if not key:
        raise EvalHarnessError(f"API key variable {api_key_env} is set neither in the environment nor in {env_file}")
    return key
