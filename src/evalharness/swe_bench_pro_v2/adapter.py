"""Adapter for the JS/TS tasks of SWE-bench Pro V2 (specs/benchmarks/swe-bench-pro-v2.md)."""

import re
import shutil
import subprocess
from pathlib import Path

import tomlkit

from evalharness import EvalHarnessError
from evalharness.split import Task

NAME = "swe-bench-pro-v2"  # SBP-1
REPO_URL = "https://github.com/scaleapi/SWE-bench_Pro-os"  # SBP-1
COMMIT = "66f92766bba642462d4bbe5479e83f91f9211862"  # SBP-1, PREP-2
TASKS_SUBDIR = "v2/tasks"
EXPECTED_TASKS = 149  # SBP-3
REPOS = {"NodeBB/NodeBB", "protonmail/webclients", "element-hq/element-web", "tutao/tutanota"}  # SBP-2

TASK_ID = re.compile(r"instance_(?P<org>.+?)__(?P<repo>.+?)-[0-9a-f]{40}(-.*)?")  # SBP-4
UPSTREAM_TEST = "upstream_test.sh"
TEST_WRAPPER = Path(__file__).with_name("test.sh")

# SBP-5: the images keep the repo in /app or /testbed, as the upstream test script assumes.
REPO_DIR = "cd /app 2>/dev/null || cd /testbed || exit 1"
GIT = "git -c safe.directory='*'"
# Files untracked at the start come with the image (NodeBB ships Redis data in /app) and are in the verifier's
# fresh container too; as part of the patch they would make it fail to apply.
# No image has a git identity, so the agent's `git commit` would fail; repo-local, so not part of the patch.
HEALTHCHECK = (
    f"{REPO_DIR}; {GIT} update-ref refs/base HEAD && "
    f"{GIT} config user.name agent && {GIT} config user.email agent@localhost && "
    f"{GIT} ls-files --others --exclude-standard | sed 's|^|/|' >> .git/info/exclude"
)
COLLECT = (
    f"{REPO_DIR}; mkdir -p /logs/artifacts && "
    f"{GIT} add -A && {GIT} diff --cached --binary refs/base > /logs/artifacts/model.patch"
)
COLLECT_TIMEOUT_SEC = 300.0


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
        git = ["git", "-c", "core.autocrlf=false", *args]
        result = subprocess.run(git, cwd=dest, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            raise EvalHarnessError(f"git {' '.join(args)} failed for {url}:\n{result.stderr.strip()}")
    return dest / TASKS_SUBDIR


def repo_of(task_id: str) -> str:
    match = TASK_ID.fullmatch(task_id)
    if match is None:
        raise EvalHarnessError(f"{NAME}: task id {task_id} doesn't match instance_<org>__<repo>-<sha>")
    return f"{match['org']}/{match['repo']}"


def build(upstream_tasks: Path, out: Path) -> list[Task]:
    """Write the kept tasks, transformed, into ``out``; an unexpected kept task fails (PREP-6, SBP-7)."""
    out.mkdir(parents=True)
    tasks = []
    for source in sorted(p for p in upstream_tasks.iterdir() if p.is_dir()):
        repo = repo_of(source.name)
        if repo not in REPOS:
            continue
        shutil.copytree(source, out / source.name)
        transform(out / source.name)
        tasks.append(Task(id=source.name, stratum=repo))  # SBP-9
    return tasks


def transform(task_dir: Path) -> None:
    """SBP-5..8: record HEAD before the agent, collect the patch after it, grade it in a fresh container."""
    toml_path = task_dir / "task.toml"
    test_sh = task_dir / "tests" / "test.sh"
    try:
        doc = tomlkit.parse(toml_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvalHarnessError(f"{NAME}: task {task_dir.name}: unreadable task.toml ({exc})") from exc
    verifier = doc.get("verifier", {})
    environment = doc.get("environment", {})
    unexpected = (
        verifier.get("collect") not in (None, [])
        or "environment_mode" in verifier
        or "healthcheck" in environment
        or not test_sh.is_file()
    )
    if unexpected:  # SBP-7
        raise EvalHarnessError(f"{NAME}: task {task_dir.name} has an unexpected shape; the adapter needs updating")

    verifier = doc.setdefault("verifier", tomlkit.table())
    verifier["environment_mode"] = "separate"
    verifier["collect"] = tomlkit.aot()
    verifier["collect"].append({"command": COLLECT, "timeout_sec": COLLECT_TIMEOUT_SEC})
    environment = doc.setdefault("environment", tomlkit.table())
    environment["healthcheck"] = {"command": HEALTHCHECK}
    toml_path.write_text(tomlkit.dumps(doc), encoding="utf-8", newline="\n")  # PREP-15

    # SBP-6: the upstream script runs unchanged, after the wrapper applied the patch.
    test_sh.rename(test_sh.with_name(UPSTREAM_TEST))
    shutil.copyfile(TEST_WRAPPER, test_sh)
    test_sh.chmod(0o755)
