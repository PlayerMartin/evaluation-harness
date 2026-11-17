"""Build the Pi agent dir (PI_CODING_AGENT_DIR) for an agent config: the same dir runs in a trial or locally."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from evalharness.config import Agent, ConfigError

TURN_LIMIT_SOURCE = Path(__file__).with_name("turn_limit.ts")
TURN_LIMIT_NAME = "evalharness-turn-limit"
_EXT_SUFFIXES = (".ts", ".js", ".mjs")
# Generated here, or meaningless inside a sandbox without network.
_REJECTED_PI_DIR_FILES = ("models.json", "auth.json", "mcp.json")


def build(agent: Agent, dest: Path) -> None:
    """Write ``dest`` from scratch. Pi writes into its agent dir, so trials get a copy, never this dir."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    if agent.pi_dir is not None:
        _copy_pi_dir(agent.pi_dir, dest)
    (dest / "models.json").write_text(json.dumps(models_json(agent), indent=2) + "\n", encoding="utf-8")

    ext_root = dest / "extensions"
    ext_root.mkdir(exist_ok=True)
    for ext in agent.extensions:
        source = ext.source
        check_extension(source)
        target = ext_root / (ext.resolved_name + (source.suffix if source.is_file() else ""))
        if target.exists() or target.with_suffix("").exists():
            raise ConfigError(f"Two extensions are named {ext.resolved_name!r}; set 'name' on one")
        if source.is_file():
            shutil.copyfile(source, target)
        else:
            shutil.copytree(source, target, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    if agent.max_turns is not None:
        turn_limit = ext_root / TURN_LIMIT_NAME
        turn_limit.mkdir()
        source = TURN_LIMIT_SOURCE.read_text(encoding="utf-8")
        (turn_limit / "index.ts").write_text(source.replace("__MAX_TURNS__", str(agent.max_turns)), encoding="utf-8")


def models_json(agent: Agent) -> dict[str, Any]:
    endpoint, spec = agent.endpoint_config, agent.model_spec
    model: dict[str, Any] = {"id": agent.model}
    if spec.context_window:
        model["contextWindow"] = spec.context_window
    if spec.max_tokens:
        model["maxTokens"] = spec.max_tokens
    if spec.reasoning or agent.thinking not in (None, "off"):
        model["reasoning"] = True
    if agent.thinking in ("xhigh", "max"):
        # Pi clamps levels a custom model doesn't declare; map the level to itself so it is sent as asked.
        model["thinkingLevelMap"] = {agent.thinking: agent.thinking}
    if spec.thinking_budget_field:
        model["compat"] = {"thinkingTokenBudgetField": spec.thinking_budget_field}
    provider = {
        "baseUrl": endpoint.base_url,
        "apiKey": f"${endpoint.api_key_env}",
        "api": endpoint.api,
        "models": [model],
    }
    return {"providers": {endpoint.name: provider}}


def check_extension(source: Path) -> None:
    """Pi discovers extensions/x.ts, extensions/d/index.ts and extensions/d/package.json with pi.extensions."""
    if not source.exists():
        raise ConfigError(f"Extension not found: {source}")
    if source.is_file():
        if source.suffix not in _EXT_SUFFIXES:
            raise ConfigError(f"Extension file {source} must be one of {', '.join(_EXT_SUFFIXES)}")
        return
    package_json = source / "package.json"
    pkg = _read_json(package_json) if package_json.is_file() else {}
    listed = (pkg.get("pi") or {}).get("extensions")
    if not listed and not any((source / f"index{s}").is_file() for s in _EXT_SUFFIXES):
        raise ConfigError(f"Pi won't load {source}: it needs index.ts (or .js) or a package.json listing pi.extensions")
    for entry in listed or []:
        if not (source / entry).resolve().is_relative_to(source.resolve()) or not (source / entry).exists():
            raise ConfigError(f"Extension {source}: pi.extensions entry {entry!r} is missing or outside the folder")
    # Nothing is installed in the sandbox (no network), so dependencies must already be in node_modules.
    missing = sorted(
        d for d in pkg.get("dependencies") or {} if not (source / "node_modules" / d / "package.json").is_file()
    )
    if missing:
        raise ConfigError(
            f"Extension {source} is missing dependencies {', '.join(missing)}; run `npm install --omit=dev` in it"
        )


def _copy_pi_dir(pi_dir: Path, dest: Path) -> None:
    if not pi_dir.is_dir():
        raise ConfigError(f"pi_dir not found: {pi_dir}")
    for name in _REJECTED_PI_DIR_FILES:
        if (pi_dir / name).exists():
            raise ConfigError(f"{pi_dir / name}: evalharness writes {name} itself or doesn't support it")
    settings = pi_dir / "settings.json"
    if settings.is_file() and "packages" in _read_json(settings):
        raise ConfigError(f"{settings}: 'packages' would be installed at startup, but the sandbox has no network")
    for extension in sorted((pi_dir / "extensions").glob("*")) if (pi_dir / "extensions").is_dir() else []:
        check_extension(extension)
    shutil.copytree(pi_dir, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git", "__pycache__"))


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ConfigError(f"Invalid {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"Invalid {path}: expected a JSON object")
    return data
