"""Everything that talks to Harbor: trial config layers, `harbor trials start`, reading result.json."""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml
from harbor.models.trial.config import TrialConfig
from harbor.models.trial.result import TrialResult

from evalharness import EvalHarnessError
from evalharness.config import deep_merge

# (task dir, config layer files, trial log file, env) -> harbor's exit code
TrialRunner = Callable[[Path, list[Path], Path, dict[str, str]], int]


def write_layer(config: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def validate_layers(task_dir: Path, layers: list[Path]) -> TrialConfig:
    """Harbor merges the layers itself (`-c` repeated); this approximation only checks the schema."""
    merged: dict[str, Any] = {"task": {"path": str(task_dir)}}
    for layer in layers:
        merged = deep_merge(merged, yaml.safe_load(layer.read_text(encoding="utf-8")) or {})
    return TrialConfig.model_validate(merged)


def run_trial(task_dir: Path, layers: list[Path], log_file: Path, env: dict[str, str]) -> int:
    """One trial. `--trial-name` is ignored when configs are given, so trial_name/trials_dir live in a layer."""
    args = [harbor_executable(), "trials", "start", "-p", str(task_dir)]
    for layer in layers:
        args += ["-c", str(layer)]
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("w", encoding="utf-8") as log:
        return subprocess.run(args, stdout=log, stderr=subprocess.STDOUT, env=env, check=False).returncode


def read_result(trial_dir: Path) -> TrialResult | None:
    path = trial_dir / "result.json"
    if not path.is_file():
        return None
    return TrialResult.model_validate_json(path.read_text(encoding="utf-8"))


def harbor_executable() -> str:
    scripts = Path(sys.executable).parent
    for name in ("harbor", "harbor.exe"):
        if (scripts / name).exists():
            return str(scripts / name)
    found = shutil.which("harbor")
    if not found:
        raise EvalHarnessError("harbor executable not found; install the project with `uv sync`")
    return found
