"""Adapter for the TS/JS splits of SWE-bench-Live MultiLang (specs/benchmarks/swe-bench-live-multilang.md)."""

import json
import re
import shutil
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import pyarrow.parquet as pq
import tomlkit

from evalharness import EvalHarnessError
from evalharness.split import Task

NAME = "swe-bench-live-multilang"  # SBL-1
BASE_URL = "https://huggingface.co/datasets/SWE-bench-Live/MultiLang/resolve"  # SBL-1
REVISION = "b0c7fbf2a4b5c67823518c9a249cbdc4d61d67f2"  # SBL-1, PREP-2
SPLITS = ("ts", "js")  # SBL-1, SBL-9
EXPECTED_TASKS = 189  # SBL-3
# SBL-2: the gold patch changes no JS/TS file.
NOT_JS_TS = {
    "stdlib-js__stdlib-7672",
    "MultiQC__MultiQC-3242",
    "asciidwango__js-primer-1834",
    "asciidwango__js-primer-1837",
    "simple-icons__simple-icons-13659",
    "reactjs__react-rails-1418",
    "notionnext-org__NotionNext-4316",
    "notionnext-org__NotionNext-4338",
}
# SBL-2: docker_image missing on Docker Hub (manifest request 401, 2026-12-11).
MISSING_IMAGE = {"Automattic__mongoose-16153", "proj4js__proj4js-560", "Mintplex-Labs__anything-llm-5252"}
# SBL-2: the gold patch scores 0.0 in our verifier
GOLD_FAILS = {
    "TanStack__router-4751",
    "cloudflare__workers-sdk-10032",
    "cloudflare__workers-sdk-10209",
    "excalidraw__excalidraw-9760",
    "recharts__recharts-6124",
    "remotion-dev__remotion-5529",
    "vercel__ai-7326",
    "facebook__stylex-1209",
    "hotwired__turbo-1421",
    "open-gsd__gsd-core-2079",
    "open-gsd__gsd-core-2233",
    "taiga-family__taiga-ui-11501",
    "stdlib-js__stdlib-5914",
}
# SBL-2: an F2P id holds a test duration, so it recurs only by chance.
DURATION_IDS = {"camunda__camunda-modeler-5121"}
# SBL-2: the gold patch scored both 0.0 and 1.0 in the repeated gold check.
FLAKY_GOLD = {"formbricks__formbricks-6302"}
# SBL-2: the gold check hits the 3000 s verifier timeout, alone on an idle machine.
VERIFIER_TIMEOUT = {
    "TanStack__router-4629",
    "better-auth__better-auth-4175",
    "maplibre__maplibre-gl-js-6216",
    "puppeteer__puppeteer-14826",
}

INSTANCE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")  # SBL-4
BASE_COMMIT = re.compile(r"[0-9a-f]{40}")  # SBL-4
STRING_COLUMNS = (
    "instance_id",
    "base_commit",
    "docker_image",
    "problem_statement",
    "patch",
    "test_patch",
    "log_parser",
)
LIST_COLUMNS = ("rebuild_cmds", "test_cmds", "print_cmds", "FAIL_TO_PASS", "PASS_TO_PASS")
NON_EMPTY = ("docker_image", "problem_statement", "patch", "test_patch", "test_cmds", "print_cmds", "FAIL_TO_PASS")

PACKAGE_DIR = Path(__file__).parent
SHARED_TEST_FILES = ("test.sh", "grade.py")  # SBL-5

# SBL-6: every checked image keeps the repo in /testbed (its workdir).
GIT = "git -c safe.directory='*'"
# Files untracked at the start come with the image and are in the verifier's fresh container too; as part of the
# patch they would make it fail to apply. Images have no git identity, so the agent's `git commit` would fail.
HEALTHCHECK = (
    f"cd /testbed && {GIT} config user.name agent && {GIT} config user.email agent@localhost && "
    f"{GIT} ls-files --others --exclude-standard | sed 's|^|/|' >> .git/info/exclude && "
    # SBL-6: the start as the image ships it; some images ship tracked files changed against the base.
    f'start=$({GIT} stash create) && {GIT} update-ref refs/start "${{start:-HEAD}}"'
)
HEALTHCHECK_TIMEOUT_SEC = 300.0  # SBL-6: Harbor's 30 s default timed out when several containers started at once
COLLECT_TIMEOUT_SEC = 300.0
# SBL-10: RepoLaunch images keep refs newer than the base; the agent could read the fix from them offline.
STRIP_HISTORY = (
    f"cd /testbed"
    f' && for remote in $({GIT} remote); do {GIT} remote remove "$remote"; done'
    f" && keep=$({GIT} symbolic-ref -q HEAD || true)"
    f" && {GIT} for-each-ref --format='%(refname)' | while read -r ref; do"
    f' if [ "$ref" != "$keep" ]; then {GIT} update-ref -d "$ref"; fi; done'
    f" && rm -f .git/FETCH_HEAD .git/ORIG_HEAD .git/MERGE_HEAD .git/CHERRY_PICK_HEAD"
    f" && {GIT} reflog expire --expire=now --all"
    f" && {GIT} gc --prune=now --quiet"
)
SOLVE_SH = "#!/bin/bash\nset -euo pipefail\ncd /testbed\ngit apply --whitespace=nowarn /solution/solution.patch\n"
# SBL-7: the print commands' output, as upstream parses it; grade.py reads the path from config.json:
# https://github.com/microsoft/SWE-bench-Live/blob/f04ca5c17493fea076b3ae0eee7d21916c074bda/evaluation/evaluation.py#L178
LOG = "/logs/verifier/post_patch_log.txt"


@dataclass(frozen=True)
class Row:
    """One upstream dataset row, the columns the adapter uses (SBL-5)."""

    split: str
    instance_id: str
    repo: str
    base_commit: str
    docker_image: str
    problem_statement: str
    patch: str
    test_patch: str
    log_parser: str
    rebuild_cmds: tuple[str, ...]
    test_cmds: tuple[str, ...]
    print_cmds: tuple[str, ...]
    fail_to_pass: tuple[str, ...]
    pass_to_pass: tuple[str, ...]

    @property
    def kept(self) -> bool:
        dropped = NOT_JS_TS | MISSING_IMAGE | GOLD_FAILS | DURATION_IDS | FLAKY_GOLD | VERIFIER_TIMEOUT  # SBL-2
        return self.instance_id not in dropped

    @property
    def run_tests_sh(self) -> str:
        # SBL-7: each list joined with " ; " and sent to one shell, as upstream's run_instance does:
        # https://github.com/microsoft/SWE-bench-Live/blob/f04ca5c17493fea076b3ae0eee7d21916c074bda/evaluation/evaluation.py#L220-L222
        return (
            f"{' ; '.join(self.rebuild_cmds)}\n"
            f"{' ; '.join(self.test_cmds)}\n"
            f"{{ {' ; '.join(self.print_cmds)} ; }} > {LOG} 2>&1\n"
        )


def parquet_url(base_url: str, split: str) -> str:
    return f"{base_url}/{REVISION}/data/{split}-00000-of-00001.parquet"


def fetch(dest: Path, base_url: str) -> dict[str, Path]:
    """The pinned parquet file of each split (PREP-2), downloaded into ``dest``."""
    files = {}
    for split in SPLITS:
        url = parquet_url(base_url, split)
        path = dest / f"{split}.parquet"
        try:
            urllib.request.urlretrieve(url, path)
        except (urllib.error.URLError, OSError) as exc:
            raise EvalHarnessError(f"{NAME}: downloading {url} failed ({exc})") from exc
        files[split] = path
    return files


def read_rows(split: str, path: Path) -> list[Row]:
    try:
        records = pq.read_table(path).to_pylist()
    except (OSError, ValueError) as exc:
        raise EvalHarnessError(f"{NAME}: unreadable {split} parquet {path} ({exc})") from exc
    return [row_from_record(split, number, record) for number, record in enumerate(records)]


def row_from_record(split: str, number: int, record: dict[str, object]) -> Row:
    """SBL-4: the shape the conversion and the grading assume; any other row fails prepare (PREP-6)."""
    name = f"{NAME}: {split} row {number} ({record.get('instance_id')})"
    for column in STRING_COLUMNS:
        if not isinstance(record.get(column), str):
            raise EvalHarnessError(f"{name}: {column} is not a string")
    for column in LIST_COLUMNS:
        value = record.get(column)
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise EvalHarnessError(f"{name}: {column} is not a list of strings")
    for column in NON_EMPTY:
        if not record[column]:
            raise EvalHarnessError(f"{name}: {column} is empty")
    if INSTANCE_ID.fullmatch(str(record["instance_id"])) is None:
        raise EvalHarnessError(f"{name}: instance_id doesn't match {INSTANCE_ID.pattern}")
    if BASE_COMMIT.fullmatch(str(record["base_commit"])) is None:
        raise EvalHarnessError(f"{name}: base_commit is not 40 lowercase hex digits")
    if "def parser(" not in str(record["log_parser"]):
        raise EvalHarnessError(f"{name}: log_parser defines no parser function")
    return Row(
        split=split,
        instance_id=str(record["instance_id"]),
        repo=str(record.get("repo", "")),
        base_commit=str(record["base_commit"]),
        docker_image=str(record["docker_image"]),
        problem_statement=str(record["problem_statement"]),
        patch=str(record["patch"]),
        test_patch=str(record["test_patch"]),
        log_parser=str(record["log_parser"]),
        rebuild_cmds=tuple(str(c) for c in record["rebuild_cmds"]),  # pyright: ignore[reportGeneralTypeIssues]
        test_cmds=tuple(str(c) for c in record["test_cmds"]),  # pyright: ignore[reportGeneralTypeIssues]
        print_cmds=tuple(str(c) for c in record["print_cmds"]),  # pyright: ignore[reportGeneralTypeIssues]
        fail_to_pass=tuple(str(t) for t in record["FAIL_TO_PASS"]),  # pyright: ignore[reportGeneralTypeIssues]
        pass_to_pass=tuple(str(t) for t in record["PASS_TO_PASS"]),  # pyright: ignore[reportGeneralTypeIssues]
    )


def build(files: dict[str, Path], out: Path) -> list[Task]:
    """Check every row (SBL-4), then write one task dir per kept row into ``out`` (SBL-5)."""
    rows = []
    for split in SPLITS:
        rows.extend(read_rows(split, files[split]))
    seen = set()
    for row in rows:
        if row.instance_id in seen:
            raise EvalHarnessError(f"{NAME}: instance_id {row.instance_id} occurs twice")
        seen.add(row.instance_id)

    out.mkdir(parents=True)
    tasks = []
    for row in sorted(rows, key=lambda r: r.instance_id):
        if not row.kept:
            continue
        write_task(row, out / row.instance_id)
        tasks.append(Task(id=row.instance_id, stratum=row.split))  # SBL-9
    return tasks


def write_text(path: Path, text: str) -> None:
    # PREP-15: newline="\n" writes the text byte-exact, so upstream's line endings (CRLF inside patches) survive.
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def write_task(row: Row, task_dir: Path) -> None:
    """SBL-5: the task dir of one row."""
    write_text(task_dir / "instruction.md", row.problem_statement)
    write_text(task_dir / "environment" / "Dockerfile", dockerfile(row))
    write_text(task_dir / "task.toml", task_toml(row))
    write_text(task_dir / "solution" / "solution.patch", row.patch)
    write_text(task_dir / "solution" / "solve.sh", SOLVE_SH)
    write_text(task_dir / "tests" / "test.patch", row.test_patch)
    write_text(task_dir / "tests" / "parser.py", row.log_parser)
    write_text(task_dir / "tests" / "run_tests.sh", row.run_tests_sh)
    config = {
        "instance_id": row.instance_id,
        "log": LOG,
        "FAIL_TO_PASS": row.fail_to_pass,
        "PASS_TO_PASS": row.pass_to_pass,
    }
    write_text(task_dir / "tests" / "config.json", json.dumps(config, indent=2) + "\n")
    for name in SHARED_TEST_FILES:
        shutil.copyfile(PACKAGE_DIR / name, task_dir / "tests" / name)
    (task_dir / "solution" / "solve.sh").chmod(0o755)
    (task_dir / "tests" / "test.sh").chmod(0o755)


def dockerfile(row: Row) -> str:
    # SBL-10: the build fails if anything newer than the base is still reachable.
    check = f'test "$({GIT} rev-list --all --not {row.base_commit} --count)" = 0'
    return f"FROM {row.docker_image}\nRUN {STRIP_HISTORY} && {check}\n"


def task_toml(row: Row) -> str:
    """SBL-6..8."""
    doc = tomlkit.document()
    doc["schema_version"] = "1.4"
    doc["task"] = {"name": f"swe-bench-live/{row.instance_id}"}
    doc["metadata"] = {"repo": row.repo, "base_commit": row.base_commit, "split": row.split}

    verifier = tomlkit.table()
    # SBL-8: rebuild_cmds install packages; upstream's grading container has Docker's default network:
    # https://github.com/microsoft/RepoLaunch/blob/c4b623d930f3728e5338664bb634021b98492cbf/launch/core/platforms/linux.py#L251-L266
    verifier["network_mode"] = "public"
    verifier["environment_mode"] = "separate"  # SBL-7
    # SBL-8: 3000 s; upstream's is in effect unlimited, 150 × 60 minutes per command:
    # https://github.com/microsoft/SWE-bench-Live/blob/f04ca5c17493fea076b3ae0eee7d21916c074bda/evaluation/evaluation.py#L15
    # https://github.com/microsoft/RepoLaunch/blob/c4b623d930f3728e5338664bb634021b98492cbf/launch/core/platforms/linux.py#L164-L168
    verifier["timeout_sec"] = 3000.0
    collect = tomlkit.aot()
    collect.append({"command": collect_command(), "timeout_sec": COLLECT_TIMEOUT_SEC})
    verifier["collect"] = collect
    doc["verifier"] = verifier

    doc["agent"] = {"network_mode": "no-network", "timeout_sec": 5400.0}  # SBL-8, D32

    environment = tomlkit.table()
    environment["network_mode"] = "public"
    environment["build_timeout_sec"] = 1800.0
    environment["docker_image"] = row.docker_image
    environment["os"] = "linux"
    # SBL-8: upstream's grading limits CPU_CORES and MEM_LIMIT:
    # https://github.com/microsoft/RepoLaunch/blob/c4b623d930f3728e5338664bb634021b98492cbf/launch/core/platforms/base.py#L26-L27
    environment["cpus"] = 4
    environment["memory_mb"] = 16384
    environment["healthcheck"] = {"command": HEALTHCHECK, "timeout_sec": HEALTHCHECK_TIMEOUT_SEC}
    doc["environment"] = environment
    return tomlkit.dumps(doc)


def collect_command() -> str:
    # SBL-6: staged against the start, so uncommitted work and commits both count.
    # SBL-6: renamed only once complete, so a failed or cut-off hook leaves no patch for the verifier to miss.
    return (
        f"cd /testbed && mkdir -p /logs/artifacts && "
        f"{GIT} add -A && {GIT} diff --cached --binary refs/start > /logs/artifacts/model.patch.tmp && "
        "mv /logs/artifacts/model.patch.tmp /logs/artifacts/model.patch"
    )
