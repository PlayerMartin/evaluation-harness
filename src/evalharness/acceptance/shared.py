"""Shared acceptance helpers: the task file readers of every benchmark's facts (ACC-26), patches, test paths."""

import json
import re
import tomllib
from pathlib import Path

from unidiff.patch import PatchSet

from evalharness.acceptance.entity import Patch, PatchFile

# ACC-13, ACC-21: test paths.
TEST_SEGMENTS = {
    "__tests__",
    "__tests",
    "__snapshots__",
    "__mocks__",
    "__fixtures__",
    "test",
    "tests",
    "spec",
    "specs",
    "e2e",
    "fixture",
    "fixtures",
    "testdata",
    "test-data",
}
TEST_NAME = re.compile(
    r"(?:[.\-_]test|\.spec)\.(?:js|jsx|ts|tsx|mjs|cjs|mts|cts)$|\.test-d\.ts$|\.snap$|^test\."
    # Test runner configs: they choose which tests run and how, not the code under test.
    r"|^(?:vitest|jest|playwright)(?:\.[\w-]+)?\.config\.\w+$|^karma\.conf\.\w+$|^\.mocharc"
)


def read_toml(task_dir: Path) -> dict:
    return tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def task_image(task_dir: Path, toml: dict) -> str:
    """ACC-5: the `docker_image`, else the image the Dockerfile builds on (its first `FROM`)."""
    image = toml.get("environment", {}).get("docker_image")
    if image:
        return str(image)
    for line in read_text(task_dir / "environment" / "Dockerfile").splitlines():
        words = line.split()
        if words and words[0].upper() == "FROM":
            return [w for w in words[1:] if not w.startswith("--")][0]
    raise ValueError("no FROM in environment/Dockerfile")


def verifier_timeout_sec(toml: dict) -> float:
    return float(toml["verifier"]["timeout_sec"])


def verifier_offline(toml: dict) -> bool:
    return toml["verifier"].get("network_mode") == "no-network"


def read_patch(path: Path) -> Patch:
    return parse_patch(read_text(path))


def is_test_path(path: str) -> bool:
    parts = path.split("/")
    return bool(TEST_SEGMENTS & set(parts[:-1])) or bool(TEST_NAME.search(parts[-1]))


def parse_patch(text: str) -> Patch:
    """Each file a git diff changes, with its added and removed lines."""
    files = []
    for patched in PatchSet(text):
        added: list[str] = []
        removed: list[str] = []
        for hunk in patched:
            added += [line.value.removesuffix("\n") for line in hunk if line.is_added]
            removed += [line.value.removesuffix("\n") for line in hunk if line.is_removed]
        # git quotes a path with unusual characters (e.g. non-ASCII); unidiff keeps the quotes.
        path = patched.path.strip('"')
        files.append(PatchFile(path=path, new=patched.is_added_file, added=tuple(added), removed=tuple(removed)))
    return Patch(text=text, files=tuple(files))
