"""Adapter for the TS/JS tasks of DeepSWE 1.1 (specs/benchmarks/deepswe.md)."""

import re
import shutil
import subprocess
from pathlib import Path

import tomlkit
from tomlkit.toml_document import TOMLDocument

from evalharness import EvalHarnessError
from evalharness.split import Task

NAME = "deepswe"  # DSW-1
REGISTRY_DATASET = "datacurve/deep-swe-1-1"  # DSW-1
DIGEST = "sha256:5affcd534fd90ac85d202d4c63f8b35ddc942140afdd5d60014a21365440a2f5"  # DSW-1, PREP-2
EXPECTED_TASKS = 37  # DSW-3
DEV_FRACTION = 0.3  # DSW-9, SPLIT-9
LANGUAGES = {"typescript", "javascript"}  # DSW-2
# DSW-2: labelled typescript upstream, but their gold patches change only Python / Go files.
MISLABELLED = {"httpx-deterministic-cookie-store", "prometheus-transactional-reload-status"}
DROPPED = {"koota-composite-trait-aspects"}  # DSW-2: a verified issue in the task
TEST_FILES = {"Dockerfile", "config.json", "grader.py", "test.patch", "test.sh"}  # DSW-7
# DSW-7: eicrud-keyset-pagination-cursor has the short commit 68dafce; git fails on it if ever ambiguous.
BASE_COMMIT = re.compile(r"[0-9a-f]{7,40}")

# DSW-5: every task image keeps the repo in /app, as upstream's collect hook and grader assume.
GIT = "git -c safe.directory='*'"
# Files untracked at the start come with the image and are in the verifier's fresh container too; as part of the
# patch they would make it fail to apply. No image has a git identity, so the agent's `git commit` would fail.
HEALTHCHECK = (
    f"cd /app && {GIT} config user.name agent && {GIT} config user.email agent@localhost && "
    f"{GIT} ls-files --others --exclude-standard | sed 's|^|/|' >> .git/info/exclude"
)
HEALTHCHECK_TIMEOUT_SEC = 300.0  # DSW-5: Harbor's 30 s default timed out when several containers started at once
COLLECT_TIMEOUT_SEC = 300.0
# DSW-5: also covered by Harbor's /logs/artifacts convention dir; declared twice, Harbor marks it skipped and
# `harbor trials regrade` refuses the trial.
UPSTREAM_ARTIFACT = "/logs/artifacts/model.patch"
SHEBANG = "#!/bin/bash\n"
# DSW-6: upstream grades the base state without a patch; a missing one means the collect hook failed. Exiting before
# upstream's trap is set leaves no reward, so the attempt is an infrastructure error.
MISSING_PATCH = '[ -f /logs/artifacts/model.patch ] || { echo "No model.patch: the collect hook failed"; exit 1; }\n'


def collect_command(base_commit: str) -> str:
    # DSW-5: staged against the fixed base, so uncommitted work counts too (upstream diffed HEAD, i.e. commits only).
    # DSW-5: renamed only once complete, so a failed or cut-off hook leaves no patch for the verifier to miss.
    return (
        f"cd /app && mkdir -p /logs/artifacts && "
        f"{GIT} add -A && {GIT} diff --cached --binary {base_commit} > /logs/artifacts/model.patch.tmp && "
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


def read_task_toml(task_dir: Path) -> TOMLDocument:
    try:
        return tomlkit.parse((task_dir / "task.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvalHarnessError(f"{NAME}: task {task_dir.name}: unreadable task.toml ({exc})") from exc


def build(upstream_tasks: Path, out: Path) -> list[Task]:
    """Write the kept tasks, transformed, into ``out``; an unexpected kept task fails (PREP-6, DSW-7)."""
    out.mkdir(parents=True)
    tasks = []
    for source in sorted(p for p in upstream_tasks.iterdir() if p.is_dir()):
        doc = read_task_toml(source)
        language = doc.get("metadata", {}).get("language")
        if language is None:  # DSW-4
            raise EvalHarnessError(f"{NAME}: task {source.name} has no [metadata] language")
        if language not in LANGUAGES or source.name in MISLABELLED or source.name in DROPPED:
            continue
        check_shape(source, doc)
        shutil.copytree(source, out / source.name)
        transform(out / source.name, doc)
        tasks.append(Task(id=source.name, stratum=str(language)))  # DSW-9
    return tasks


def check_shape(task_dir: Path, doc: TOMLDocument) -> None:
    """DSW-7: the shape the transform and the grading assume."""
    verifier = doc.get("verifier", {})
    tests = task_dir / "tests"
    test_files = {p.name for p in tests.iterdir()} if tests.is_dir() else set()
    expected = (
        doc.get("schema_version") == "1.3"
        and verifier.get("environment_mode") == "separate"
        and len(verifier.get("collect", [])) == 1
        and "healthcheck" not in doc.get("environment", {})
        and doc.get("artifacts") == [UPSTREAM_ARTIFACT]
        and BASE_COMMIT.fullmatch(str(doc.get("metadata", {}).get("base_commit_hash", ""))) is not None
        and test_files == TEST_FILES
        and (tests / "test.sh").read_text(encoding="utf-8").startswith(SHEBANG)
    )
    if not expected:
        raise EvalHarnessError(f"{NAME}: task {task_dir.name} has an unexpected shape; the adapter needs updating")


def transform(task_dir: Path, doc: TOMLDocument) -> None:
    """DSW-5: healthcheck before the agent, our collect hook after it, no declared artifacts; DSW-6: the
    missing-patch line in test.sh; everything else unchanged (DSW-8)."""
    base_commit = str(doc["metadata"]["base_commit_hash"])  # pyright: ignore[reportIndexIssue]
    collect = tomlkit.aot()
    collect.append({"command": collect_command(base_commit), "timeout_sec": COLLECT_TIMEOUT_SEC})
    doc["verifier"]["collect"] = collect  # pyright: ignore[reportIndexIssue]
    doc["environment"]["healthcheck"] = {"command": HEALTHCHECK, "timeout_sec": HEALTHCHECK_TIMEOUT_SEC}  # pyright: ignore[reportIndexIssue]
    doc["artifacts"] = tomlkit.array()
    (task_dir / "task.toml").write_text(tomlkit.dumps(doc), encoding="utf-8", newline="\n")  # PREP-15
    test_sh = task_dir / "tests" / "test.sh"
    text = test_sh.read_text(encoding="utf-8")
    test_sh.write_text(SHEBANG + MISSING_PATCH + text.removeprefix(SHEBANG), encoding="utf-8", newline="\n")
