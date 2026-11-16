"""Agent profiles: one YAML file describes the Pi configuration under test.

Example::

    name: pi-sonnet
    model: anthropic/claude-sonnet-5-5
    api_key_env: ANTHROPIC_API_KEY
    pi_version: 0.85.1
    thinking: medium
    extensions:
      - ./extensions/plan-first/               # extension folder
      - ./extensions/test-runner/
      - source: ./extensions/budget/           # long form when settings are needed
        env: { BUDGET_USD: "2.00" }
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

ThinkingLevel = Literal["off", "minimal", "low", "medium", "high", "xhigh", "max"]

_EXT_SUFFIXES = (".ts", ".js", ".mjs")
_SLUG = re.compile(r"[^a-z0-9]+")


class ProfileError(ValueError):
    pass


class ExtensionSpec(BaseModel):
    """One Pi extension. Written in YAML as a plain string or as a mapping."""

    model_config = ConfigDict(extra="forbid")

    source: str
    env: dict[str, str] = Field(default_factory=dict)
    needs_network: bool = False
    name: str | None = None

    _base_dir: Path = PrivateAttr(default=Path("."))

    @model_validator(mode="before")
    @classmethod
    def _from_string(cls, data: Any) -> Any:
        if isinstance(data, str):
            data = {"source": data}
        return data

    @property
    def local_path(self) -> Path:
        path = Path(self.source).expanduser()
        if not path.is_absolute():
            path = self._base_dir / path
        return path.resolve()

    @property
    def resolved_name(self) -> str:
        return _slug(self.name or self.local_path.stem)

    def check_exists(self) -> None:
        if not self.local_path.exists():
            raise ProfileError(
                f"Extension not found: {self.local_path} (source {self.source!r})"
            )
        if not self.local_path.is_dir():
            raise ProfileError(
                f"Extension {self.source!r} is a file; extensions must be folders, "
                f"e.g. extensions/hello/ containing hello.ts"
            )

    def check_dependencies(self) -> None:
        """The folder's package.json ``dependencies`` must already be in its node_modules.

        Nothing is installed in the container, so extensions ship ready to run.
        """
        root = self.local_path
        package_json = root / "package.json"
        if not package_json.is_file():
            return
        deps = (
            json.loads(package_json.read_text(encoding="utf-8")).get("dependencies")
            or {}
        )
        missing = sorted(
            d
            for d in deps
            if not (root / "node_modules" / d / "package.json").is_file()
        )
        if missing:
            raise ProfileError(
                f"Extension {root} is missing dependencies {', '.join(missing)}; "
                f"run `npm install --omit=dev` in it first"
            )

    def entry_points(self) -> list[str]:
        """Files Pi should load, relative to the extension folder.

        Uses package.json ``pi.extensions``, then ``main``, then ``index.ts``/``index.js``,
        then every top-level .ts/.js/.mjs file.
        """
        self.check_exists()
        root = self.local_path
        package_json = root / "package.json"
        targets = [root]
        if package_json.is_file():
            pkg = json.loads(package_json.read_text(encoding="utf-8"))
            listed = (pkg.get("pi") or {}).get("extensions")
            if isinstance(listed, list):
                targets = [root / e for e in listed]
            elif pkg.get("main"):
                targets = [root / pkg["main"]]
        entries: list[str] = []
        for target in targets:
            for file in _expand(target.resolve()):
                if not file.is_relative_to(root):
                    raise ProfileError(f"Extension entry {file} is outside {root}")
                entries.append(file.relative_to(root).as_posix())
        return entries


class AgentProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    model: str = Field(description="provider/model, e.g. anthropic/claude-sonnet-5-5")
    api_key_env: str | None = Field(
        default=None,
        description="Name of the env var holding the API key (never the key)",
    )
    base_url: str | None = None
    model_api: str | None = Field(
        default=None,
        description="API style for a custom endpoint (Harbor Pi 'model_api')",
    )
    pi_version: str | None = None
    thinking: ThinkingLevel | None = None
    max_turns: int | None = Field(default=None, ge=1)
    prompt_template: Path | None = None
    skills: list[Path] = Field(default_factory=list)
    extensions: list[ExtensionSpec] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    extra_args: list[str] = Field(
        default_factory=list,
        description="Extra raw arguments appended to the pi command",
    )

    _source_path: Path | None = PrivateAttr(default=None)

    @property
    def source_path(self) -> Path | None:
        return self._source_path

    def validate_files(self) -> None:
        names: set[str] = set()
        for ext in self.extensions:
            ext.entry_points()  # raises if the folder is missing or has nothing to load
            ext.check_dependencies()
            if ext.resolved_name in names:
                raise ProfileError(
                    f"Two extensions resolve to the name {ext.resolved_name!r}; set 'name' on one"
                )
            names.add(ext.resolved_name)
        for path in [self.prompt_template, *self.skills]:
            if path is not None and not path.exists():
                raise ProfileError(f"File not found: {path}")
        self.merged_env()  # raises on conflicts

    def merged_env(self) -> dict[str, str]:
        env = dict(self.env)
        for ext in self.extensions:
            for key, value in ext.env.items():
                if key in env and env[key] != value:
                    raise ProfileError(
                        f"Env var {key!r} is set to different values by the profile/extensions"
                    )
                env[key] = value
        return env

    def content_hash(self) -> str:
        """Hash of the profile *and* every local file it references."""
        h = hashlib.sha256()
        h.update(json.dumps(self.model_dump(mode="json"), sort_keys=True).encode())
        local_paths = [e.local_path for e in self.extensions]
        local_paths += [
            p for p in [self.prompt_template, *self.skills] if p is not None
        ]
        for path in local_paths:
            _hash_path(h, path)
        return h.hexdigest()[:16]


def load_profile(path: Path | str) -> AgentProfile:
    path = Path(path).resolve()
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError as exc:
        raise ProfileError(f"Profile not found: {path}") from exc
    profile = AgentProfile.model_validate(data)
    base = path.parent
    profile._source_path = path
    for ext in profile.extensions:
        ext._base_dir = base
    if profile.prompt_template is not None:
        profile.prompt_template = _resolve(base, profile.prompt_template)
    profile.skills = [_resolve(base, p) for p in profile.skills]
    profile.validate_files()
    return profile


def _resolve(base: Path, path: Path) -> Path:
    path = path.expanduser()
    return (path if path.is_absolute() else base / path).resolve()


def _slug(value: str) -> str:
    slug = _SLUG.sub("-", value.lower()).strip("-")
    if not slug:
        raise ProfileError(f"Cannot derive an extension name from {value!r}")
    return slug


def _expand(path: Path) -> list[Path]:
    if not path.exists():
        raise ProfileError(f"Extension entry not found: {path}")
    if path.is_file():
        return [path]
    for index in ("index.ts", "index.js"):
        if (path / index).is_file():
            return [path / index]
    files = sorted(
        p for p in path.iterdir() if p.is_file() and p.suffix in _EXT_SUFFIXES
    )
    if not files:
        raise ProfileError(f"No extension files in {path}")
    return files


def _hash_path(h: hashlib._Hash, path: Path) -> None:
    files = (
        [path] if path.is_file() else sorted(p for p in path.rglob("*") if p.is_file())
    )
    for file in files:
        rel = file.name if file == path else file.relative_to(path).as_posix()
        if "node_modules" in Path(rel).parts:
            continue
        h.update(rel.encode())
        h.update(file.read_bytes())
