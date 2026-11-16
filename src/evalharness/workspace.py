"""On-disk layout of a workspace (by default the current directory)::

manifests/<benchmark>/<version>/split.json   committed
runs/<run_id>/                               results, Harbor jobs, metadata
.cache/datasets/<benchmark>/<version>/        prepared Harbor tasks
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values


@dataclass(frozen=True)
class Workspace:
    root: Path

    @property
    def manifests(self) -> Path:
        return self.root / "manifests"

    @property
    def runs(self) -> Path:
        return self.root / "runs"

    def dataset_cache(self, benchmark: str, version: str) -> Path:
        path = self.root / ".cache" / "datasets" / benchmark / version
        path.mkdir(parents=True, exist_ok=True)
        return path


def load_env_file(path: Path | None) -> dict[str, str]:
    """Read a .env file with python-dotenv"""
    if path is None or not path.exists():
        return {}
    return {
        k: v for k, v in dotenv_values(path, encoding="utf-8").items() if v is not None
    }
