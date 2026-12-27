"""The Pi agent dir of a run (`PI_CODING_AGENT_DIR`): the harness under test (specs/04-pi-agent.md)."""

import json
import shutil
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.extension import Extension
from evalharness.run_setup import Setup

PROVIDER = "endpoint"  # AGENT-3
# SETUP-8: the setup's level is sent as `reasoning_effort` verbatim. Unmapped, Pi sends xhigh and max as "high" and
# off as no field (the model then thinks at its default); minimal and medium are not offered.
THINKING_LEVEL_MAP = {"off": "none", "minimal": None, "medium": None, "xhigh": "xhigh", "max": "max"}
# AGENT-3: Pi's default (3 retries, 14 s) gives up during a shared endpoint's 429 bursts; this waits about 6 min.
RETRY = {"maxRetries": 10, "baseDelayMs": 2000, "maxAgentDelayMs": 60000}


def extension_name(path: Path) -> str:
    """AGENT-8: names are compared without `.ts`, so `tools/` and `tools.ts` clash."""
    return path.name.removesuffix(".ts")


def pi_part(path: Path) -> Path:
    """AGENT-18: what Pi loads; the other files of an extension's folder stay on the host."""
    return path / "pi-extension" if (path / "pi-extension").is_dir() else path


def check_extensions(setup: Setup, extensions: tuple[Extension, ...]) -> None:
    """SETUP-10: run calls this right after load_setup, before any trial."""
    problems = extension_problems(list(setup.agent.extensions)) + feature_problems(setup, extensions)
    if problems:
        raise EvalHarnessError("invalid extensions:\n  " + "\n  ".join(problems))


def feature_problems(setup: Setup, extensions: tuple[Extension, ...]) -> list[str]:
    """SETUP-11: an extension that needs preparation is listed and switched on, or neither."""
    listed = {extension_name(path) for path in setup.agent.extensions}
    needing = [e.name for e in extensions if e.needs_preparation]
    problems = [f"agent.features.{name}: no such feature" for name in setup.agent.features if name not in needing]
    for name in needing:
        if (name in listed) != setup.agent.features.get(name, False):
            problems.append(f"{name}: needs both `agent.features.{name}: true` and its folder in `agent.extensions`")
    return problems


def extension_problems(paths: list[Path]) -> list[str]:
    """AGENT-7, AGENT-8: every path is an extension Pi's discovery loads, and names don't clash."""
    problems = []
    seen: dict[str, Path] = {}
    for path in paths:
        name = extension_name(path)
        if name in seen:
            problems.append(f"extensions {seen[name]} and {path} have the same name {name!r}")
        seen[name] = path
        problem = extension_kind_problem(pi_part(path))
        if problem:
            problems.append(f"extension {path}: {problem}")
    return problems


def extension_kind_problem(path: Path) -> str | None:
    if path.is_file():
        return None if path.suffix == ".ts" else "a single-file extension must be a .ts file"
    if not path.is_dir():
        return "not found"
    if (path / "index.ts").is_file():
        return None
    package_json = path / "package.json"
    if not package_json.is_file():
        return "a directory extension needs index.ts or a package.json declaring pi.extensions"
    try:
        package = json.loads(package_json.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"unreadable package.json ({exc})"
    declared = package.get("pi", {}).get("extensions") if isinstance(package, dict) else None
    if not isinstance(declared, list) or not declared:
        return "package.json declares no pi.extensions"
    return None


def models_json(setup: Setup) -> dict[str, object]:
    model = {
        "id": setup.model.id,
        "contextWindow": setup.model.context_window,
        "maxTokens": setup.model.max_tokens,
        "reasoning": True,
        "thinkingLevelMap": THINKING_LEVEL_MAP,
    }
    provider = {
        "baseUrl": setup.endpoint.base_url,
        "apiKey": f"${setup.endpoint.api_key_env}",  # SETUP-7: Pi reads the key from the environment
        "api": setup.endpoint.api,
        "models": [model],
    }
    return {"providers": {PROVIDER: provider}}


def settings_json(setup: Setup) -> dict[str, object]:
    return {
        "defaultProvider": PROVIDER,
        "defaultModel": setup.model.id,
        "defaultThinkingLevel": setup.model.thinking,
        "retry": RETRY,
    }


def build_agent_dir(setup: Setup, dest: Path) -> None:
    """AGENT-3: write ``dest`` with exactly the harness the setup describes, and nothing else."""
    extensions_dir = dest / "extensions"
    extensions_dir.mkdir(parents=True)
    (dest / "models.json").write_text(json.dumps(models_json(setup), indent=2) + "\n", encoding="utf-8")
    (dest / "settings.json").write_text(json.dumps(settings_json(setup), indent=2) + "\n", encoding="utf-8")
    for path in setup.agent.extensions:
        # AGENT-9: symlinks are followed; the container has only this copy and no internet to fetch packages.
        try:
            if path.is_dir():
                shutil.copytree(pi_part(path), extensions_dir / path.name)
            else:
                shutil.copyfile(path, extensions_dir / path.name)
        except (OSError, shutil.Error) as exc:
            raise EvalHarnessError(
                f"extension {path}: can't copy it, e.g. a symlink points to nothing ({exc})"
            ) from exc
