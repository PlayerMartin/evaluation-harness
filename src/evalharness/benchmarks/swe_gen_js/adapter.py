"""Adapter for the TS/JS tasks of SWE-gen-JS (specs/benchmarks/swe-gen-js.md)."""

import re
import shutil
import subprocess
from pathlib import Path

import tomlkit
from tomlkit.toml_document import TOMLDocument

from evalharness import EvalHarnessError
from evalharness.split import Task

NAME = "swe-gen-js"  # SGJ-1
REPO_URL = "https://github.com/abundant-ai/SWE-gen-JS"  # SGJ-1
COMMIT = "2b265a0b6cbd552252c7ba325346e70065ddfd22"  # SGJ-1, PREP-2
TASKS_SUBDIR = "tasks"
EXPECTED_TASKS = 766  # SGJ-3
LANGUAGES = {"typescript", "javascript"}  # SGJ-2
TS_JS_SUFFIXES = {".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte"}  # SGJ-2
LOCKFILES = {"yarn.lock", "package-lock.json", "pnpm-lock.yaml", "npm-shrinkwrap.json"}  # SGJ-2
# SGJ-2: their Dockerfile never applies bug.patch, so the image already holds the fix.
BROKEN = {"sindresorhus__execa-752", "typestrong__ts-node-1155"}
PATCHED_FILE = re.compile(r"^\+\+\+ b/(\S+)", re.MULTILINE)
UPSTREAM_TEST = "upstream_test.sh"
TEST_WRAPPER = Path(__file__).with_name("test.sh")

# SGJ-5: hooks run in the image's workdir, which is the repo; the Dockerfile deleted its .git.
GIT = "git -c safe.directory='*'"
# package.json guards against a wrong workdir (git add of /). A retry after a partial run (e.g. a timeout) finds
# .git and fails instead of building on a half-made repo.
HEALTHCHECK = (
    f"test -f package.json && test ! -e .git && {GIT} init -q && "
    f"{GIT} config user.name agent && {GIT} config user.email agent@localhost && "
    f"{GIT} add -A && {GIT} commit -q -m base && {GIT} update-ref refs/base HEAD"
)
HEALTHCHECK_TIMEOUT_SEC = 300.0
# SGJ-5: staged against the recorded base, so uncommitted work and commits both count.
COLLECT = (
    f"mkdir -p /logs/artifacts && {GIT} add -A && {GIT} diff --cached --binary refs/base > /logs/artifacts/model.patch"
)
COLLECT_TIMEOUT_SEC = 300.0
# SGJ-8: as DeepSWE (DSW-8); upstream's 600 s would end trials by wall-clock time, the turn limit is the budget (D33).
AGENT_TIMEOUT_SEC = 5400.0


def fetch(dest: Path, url: str, commit: str) -> Path:
    """The upstream tasks dir at exactly ``commit`` (PREP-2), fetched without the rest of the repo."""
    dest.mkdir(parents=True)
    steps = [
        ["init", "-q"],
        ["remote", "add", "origin", url],
        ["sparse-checkout", "set", "--no-cone", f"/{TASKS_SUBDIR}/"],
        ["fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", commit],
        ["checkout", "-q", "FETCH_HEAD"],
    ]
    for args in steps:
        # PREP-15: Git for Windows defaults to core.autocrlf=true, which would check out CRLF task files.
        # SGJ-1: a fixture path in vercel__turborepo-6279 is longer than Windows allows without core.longpaths.
        git = ["git", "-c", "core.autocrlf=false", "-c", "core.longpaths=true", *args]
        result = subprocess.run(git, cwd=dest, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            raise EvalHarnessError(f"{NAME}: git {' '.join(args)} failed for {url}:\n{result.stderr.strip()}")
    return dest / TASKS_SUBDIR


def read_task_toml(task_dir: Path) -> TOMLDocument:
    try:
        return tomlkit.parse((task_dir / "task.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvalHarnessError(f"{NAME}: task {task_dir.name}: unreadable task.toml ({exc})") from exc


def language_of(task_dir: Path, doc: TOMLDocument) -> str:
    """SGJ-4: the first `[metadata] tags` entry, which SWE-gen's prompt makes the primary language."""
    tags = doc.get("metadata", {}).get("tags")
    if not isinstance(tags, list) or not tags or not isinstance(tags[0], str):
        raise EvalHarnessError(f"{NAME}: task {task_dir.name} has no [metadata] tags")
    return tags[0]


def patched_files(task_dir: Path) -> list[str]:
    """Paths the gold patch leaves in place (deleted files show as /dev/null and are left out)."""
    try:
        fix = (task_dir / "solution" / "fix.patch").read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise EvalHarnessError(f"{NAME}: task {task_dir.name}: unreadable solution/fix.patch ({exc})") from exc
    return PATCHED_FILE.findall(fix)


def is_kept(task_dir: Path, language: str) -> bool:
    """SGJ-2, in its order."""
    if language not in LANGUAGES:
        return False
    files = patched_files(task_dir)
    if not any(Path(f).suffix in TS_JS_SUFFIXES for f in files):
        return False
    if task_dir.name in BROKEN:
        return False
    return not any(Path(f).name in LOCKFILES for f in files)


def build(upstream_tasks: Path, out: Path) -> list[Task]:
    """Write the kept tasks, transformed, into ``out``; an unexpected kept task fails (PREP-6, SGJ-7)."""
    out.mkdir(parents=True)
    tasks = []
    for source in sorted(p for p in upstream_tasks.iterdir() if p.is_dir()):
        doc = read_task_toml(source)
        language = language_of(source, doc)
        if not is_kept(source, language):
            continue
        check_shape(source, doc)
        shutil.copytree(source, out / source.name)
        transform(out / source.name, doc)
        tasks.append(Task(id=source.name, stratum=language))  # SGJ-9
    return tasks


def check_shape(task_dir: Path, doc: TOMLDocument) -> None:
    """SGJ-7: the shape the transform and the grading assume."""
    verifier = doc.get("verifier", {})
    environment = doc.get("environment", {})
    expected = (
        doc.get("version") == "1.0"
        and "schema_version" not in doc
        and set(verifier) <= {"timeout_sec", "env"}
        and "network_mode" not in doc.get("agent", {})
        and "healthcheck" not in environment
        and environment.get("allow_internet") is True
        and (task_dir / "environment" / "Dockerfile").is_file()
        and (task_dir / "tests" / "test.sh").is_file()
        and (task_dir / "solution" / "fix.patch").is_file()
    )
    if not expected:
        raise EvalHarnessError(f"{NAME}: task {task_dir.name} has an unexpected shape; the adapter needs updating")


def transform(task_dir: Path, doc: TOMLDocument) -> None:
    """SGJ-5, 6, 8: git baseline before the agent, collect after it, grading in a fresh container, agent offline."""
    verifier = doc["verifier"]
    verifier["environment_mode"] = "separate"  # pyright: ignore[reportIndexIssue]
    collect = tomlkit.aot()
    collect.append({"command": COLLECT, "timeout_sec": COLLECT_TIMEOUT_SEC})
    verifier["collect"] = collect  # pyright: ignore[reportIndexIssue]
    doc["agent"]["network_mode"] = "no-network"  # pyright: ignore[reportIndexIssue]
    doc["agent"]["timeout_sec"] = AGENT_TIMEOUT_SEC  # pyright: ignore[reportIndexIssue]
    healthcheck = {"command": HEALTHCHECK, "timeout_sec": HEALTHCHECK_TIMEOUT_SEC}
    doc["environment"]["healthcheck"] = healthcheck  # pyright: ignore[reportIndexIssue]
    (task_dir / "task.toml").write_text(tomlkit.dumps(doc), encoding="utf-8", newline="\n")  # PREP-15

    # SGJ-6: upstream's script runs unchanged, after the wrapper applied the patch.
    test_sh = task_dir / "tests" / "test.sh"
    test_sh.rename(test_sh.with_name(UPSTREAM_TEST))
    shutil.copyfile(TEST_WRAPPER, test_sh)
    test_sh.chmod(0o755)
