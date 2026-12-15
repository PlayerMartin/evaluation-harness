"""Adapter for the TypeScript tasks of SWE-rebench 07-2026 (specs/benchmarks/swe-rebench-07-2026.md)."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import tomlkit
from tomlkit.toml_document import TOMLDocument

from evalharness import EvalHarnessError
from evalharness.split import Task

NAME = "swe-rebench-07-2026"  # SRB-1
REGISTRY_DATASET = "ibragim-badertdinov/swe-rebench-07-2026"  # SRB-1
DIGEST = "sha256:727f5d0a77a15bb4dc30b9919ff47ec0a99a932aab297bea0727537953554d6d"  # SRB-1, PREP-2
EXPECTED_TASKS = 24  # SRB-3
LANGUAGE = "typescript"  # SRB-2
TEST_FILES = {"config.json", "swan_log_parsers.py", "test.sh"}  # SRB-7
BASE_COMMIT = re.compile(r"[0-9a-f]{40}")  # SRB-7
UPSTREAM_TEST = "upstream_test.sh"
TEST_WRAPPER = Path(__file__).with_name("test.sh")

# SRB-5: hooks run in the image's workdir, which is the repo in every TS image.
GIT = "git -c safe.directory='*'"
# Files untracked at the start come with the image and are in the verifier's fresh container too; as part of the
# patch they would make it fail to apply. No image has a git identity, so the agent's `git commit` would fail.
HEALTHCHECK = (
    f"test -d .git && {GIT} config user.name agent && {GIT} config user.email agent@localhost && "
    f"{GIT} ls-files --others --exclude-standard | sed 's|^|/|' >> .git/info/exclude && "
    # SRB-5: the start as the image ships it; some images ship tracked files changed against the base.
    f'start=$({GIT} stash create) && {GIT} update-ref refs/start "${{start:-HEAD}}"'
)
HEALTHCHECK_TIMEOUT_SEC = 300.0  # SRB-5: Harbor's 30 s default timed out when several containers started at once
COLLECT_TIMEOUT_SEC = 300.0
# SRB-8: as DeepSWE (DSW-8); upstream's 3000 s would end trials by wall-clock time, the turn limit is the budget.
AGENT_TIMEOUT_SEC = 5400.0


def collect_command() -> str:
    # SRB-5: staged against the start, so uncommitted work and commits both count.
    # SRB-5: renamed only once complete, so a failed or cut-off hook leaves no patch for the verifier to miss.
    return (
        f"mkdir -p /logs/artifacts && "
        f"{GIT} add -A && {GIT} diff --cached --binary refs/start > /logs/artifacts/model.patch.tmp && "
        "mv /logs/artifacts/model.patch.tmp /logs/artifacts/model.patch"
    )


def fetch(dest: Path, harbor: list[str]) -> Path:
    """The registry dataset at exactly DIGEST (PREP-2), downloaded by Harbor into ``dest``."""
    command = [*harbor, "datasets", "download", f"{REGISTRY_DATASET}@{DIGEST}", "--export", "-o", str(dest)]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    tasks = dest / REGISTRY_DATASET.split("/")[1]
    if result.returncode != 0 or not tasks.is_dir():
        output = (result.stderr or result.stdout).strip()
        raise EvalHarnessError(f"{NAME}: downloading {REGISTRY_DATASET}@{DIGEST} failed:\n{output}")
    return tasks


def read_config(task_dir: Path) -> dict[str, object]:
    """SRB-4: tests/config.json, which holds the task's language and base commit."""
    try:
        config = json.loads((task_dir / "tests" / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvalHarnessError(f"{NAME}: task {task_dir.name}: unreadable tests/config.json ({exc})") from exc
    if not isinstance(config, dict) or not isinstance(config.get("language"), str):
        raise EvalHarnessError(f"{NAME}: task {task_dir.name} has no language in tests/config.json")
    return config


def read_task_toml(task_dir: Path) -> TOMLDocument:
    try:
        return tomlkit.parse((task_dir / "task.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvalHarnessError(f"{NAME}: task {task_dir.name}: unreadable task.toml ({exc})") from exc


def build(upstream_tasks: Path, out: Path) -> list[Task]:
    """Write the kept tasks, transformed, into ``out``; an unexpected kept task fails (PREP-6, SRB-7)."""
    out.mkdir(parents=True)
    tasks = []
    for source in sorted(p for p in upstream_tasks.iterdir() if p.is_dir()):
        config = read_config(source)
        if config["language"] != LANGUAGE:
            continue
        doc = read_task_toml(source)
        check_shape(source, doc, config)
        shutil.copytree(source, out / source.name)
        transform(out / source.name, doc, str(config["base_commit"]))
        tasks.append(Task(id=source.name, stratum=LANGUAGE))  # SRB-9
    return tasks


def check_shape(task_dir: Path, doc: TOMLDocument, config: dict[str, object]) -> None:
    """SRB-7: the shape the transform and the grading assume."""
    verifier = doc.get("verifier", {})
    tests = task_dir / "tests"
    test_files = {p.name for p in tests.iterdir()} if tests.is_dir() else set()
    expected = (
        doc.get("schema_version") == "1.3"
        and verifier.get("collect") == []
        and "environment_mode" not in verifier
        and "healthcheck" not in doc.get("environment", {})
        and (task_dir / "environment" / "Dockerfile").is_file()
        and test_files == TEST_FILES
        and BASE_COMMIT.fullmatch(str(config.get("base_commit", ""))) is not None
    )
    if not expected:
        raise EvalHarnessError(f"{NAME}: task {task_dir.name} has an unexpected shape; the adapter needs updating")


def transform(task_dir: Path, doc: TOMLDocument, base_commit: str) -> None:
    """SRB-5, 6, 8: healthcheck before the agent, collect after it, grading in a fresh container, agent offline."""
    verifier = doc["verifier"]
    verifier["environment_mode"] = "separate"  # pyright: ignore[reportIndexIssue]
    collect = tomlkit.aot()
    collect.append({"command": collect_command(), "timeout_sec": COLLECT_TIMEOUT_SEC})
    verifier["collect"] = collect  # pyright: ignore[reportIndexIssue]
    doc["agent"]["network_mode"] = "no-network"  # pyright: ignore[reportIndexIssue]
    doc["agent"]["timeout_sec"] = AGENT_TIMEOUT_SEC  # pyright: ignore[reportIndexIssue]
    doc["environment"]["healthcheck"] = {"command": HEALTHCHECK, "timeout_sec": HEALTHCHECK_TIMEOUT_SEC}  # pyright: ignore[reportIndexIssue]
    (task_dir / "task.toml").write_text(tomlkit.dumps(doc), encoding="utf-8", newline="\n")  # PREP-15

    # SRB-6: upstream's script runs unchanged, after the wrapper applied the patch.
    test_sh = task_dir / "tests" / "test.sh"
    test_sh.rename(test_sh.with_name(UPSTREAM_TEST))
    shutil.copyfile(TEST_WRAPPER, test_sh)
    test_sh.chmod(0o755)
