"""Adapter for the TypeScript tasks of SWE-Bench ProMax v1 (specs/benchmarks/swe-bench-promax.md)."""

import json
import re
import shutil
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import tomlkit

from evalharness import EvalHarnessError
from evalharness.split import Task

NAME = "swe-bench-promax"  # PMX-1
BASE_URL = "https://huggingface.co/datasets/swe-bench-promax/SWE-Bench-ProMax/resolve"  # PMX-1
REVISION = "e661ecbfd2286cd61016ca1a096b17e1d39a7629"  # PMX-1, PREP-2
RECORDS_FILE = "swe-bench-promax.json"  # PMX-1: v1
EVAL_FILE = "eval.json"  # PMX-1: v1
EXPECTED_TASKS = 28  # PMX-3
LANGUAGE = "typescript"  # PMX-2
IMAGE_REPO = "key4127/refactor-dockerhub"  # PMX-4

INSTANCE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")  # PMX-4
BASE_COMMIT = re.compile(r"[0-9a-f]{40}")  # PMX-4
EXIT_MARKER = "OMNIGRIL_EXIT_CODE"  # PMX-4, PMX-8

# PMX-6: Docker Hub digests of the kept tags (API, 2026-12-11; pushed 2026-11-22).
IMAGE_DIGESTS = {
    "angular__angular-64903": "sha256:47561081f222578695559b53012ec2a50f7bd5aa27c7155ca5784df889dfc81d",
    "angular__angular-c_0362665": "sha256:68eb905d5eaf51c0dc518b9ef03a6bcb2d30fd2be7dcf8252a1f18f3951d27a8",
    "angular__angular-c_1d3b914": "sha256:4f6f05a123c6781b10ee650a810918821cbb36a3bc12a34a4e3495d24af8be7e",
    "angular__angular-c_3a6e45f": "sha256:5c27b9af3eab6fc61c5e00422015a3e526dd047583265861282896e5ffa844da",
    "angular__angular-c_4a3d39c": "sha256:15d5b9f854f5f0c36a5b61a49b7b0fa109fa97abac0ace829a0c59f50bd1bb57",
    "angular__angular-c_4f8ab4f": "sha256:642d4fffd13c992310a06afab0d5d44a9330e9940f6d6b20538162872c5a4bfd",
    "angular__angular-c_55ac384": "sha256:3172b951b570da82dcf57d44210fb203510fe8f20dc2a0865085f1fadfc2c8d1",
    "angular__angular-c_5e0dcf1": "sha256:7d8f4651ee6ac27d018d5d27ea3b310a6fbc1311f81e7e2b9182526b583f0877",
    "angular__angular-c_6960ec0": "sha256:43c3996b343bda7f953b140f3c047879caeebae36908e9592564251707c796ae",
    "angular__angular-c_7118dac": "sha256:1d24eba8e70ce6495d581a4a27df7abf67e7fa0d91b181722f9b131a51c048e4",
    "angular__angular-c_768a09d": "sha256:fa16b0b00320d0f397a04071228693ad21e416a12ed56e6b3840f452c44a0e6c",
    "angular__angular-c_815f1b1": "sha256:7bea84a42e122389d163fc91c4103e9b38d0077319c67b2c6089a27237b4496c",
    "angular__angular-c_8562667": "sha256:23061c069c7e688ff0d9a7789a2aced6eb2e25a5a1d5bf9b3dc46a91a1bf64f3",
    "angular__angular-c_92c4123": "sha256:27ca25dc3bc9bd05c9c423536ce1afce52e95551eec9115c4ef88ed1363060f3",
    "angular__angular-c_9f44b41": "sha256:72b73a5f831a6aecb16f11cc8828ca8359f6a9728e752114b26b060b1eae8650",
    "angular__angular-c_a4001c4": "sha256:e2717a97f287950f5a6698c0e50755cdaa1e0440a5bc152efd30d1b4b5185464",
    "angular__angular-c_b29e646": "sha256:395f76d6bc96645789f15d4a735dd561ec4fb70a58c48ab80fab57edb831c142",
    "angular__angular-c_b8f2a50": "sha256:91ac97f54e3354ad27a78944ed3fb915208b4e0d31ce468e4f264200c9cc34ed",
    "angular__angular-c_b973c5b": "sha256:1fd37d44ed2bad6cd525b60fe32e072450ba12b6cc057dc3014fd15239bec8aa",
    "angular__angular-c_bc9a067": "sha256:6750ffc5c668224ebe7b18d6e780d2a0c2725dee0a3c6fe40da645e36291d662",
    "angular__angular-c_c089d21": "sha256:94c10843c701c134958a2aa2490ed514314bc9b5f5e1fb24534fcf548458d257",
    "angular__angular-c_d47cf58": "sha256:a84ff6986f79596e165aa422243e2c5fa472633943be59eb436fea291dc53beb",
    "angular__angular-c_e3dcf52": "sha256:f17ea10f809d130d6ebd85c17f198fd16655356f98ef445942c1c6f1a21746ec",
    "angular__angular-c_eb4c22e": "sha256:a560ea17c1c0afad2914b20c5d09789c0f651144091b56f5be2ff77d221df932",
    "angular__angular-c_f320700": "sha256:99acc99d7af79fcd148b2e997455a312787915f4708f4babdc7beafedb2327a4",
    "ant-design__ant-design-52470": "sha256:3da559ede9a3c1670867ab58d5b57f6ead1cb0eec41a12e7874d9aab7ddb15e7",
    "ant-design__ant-design-53739": "sha256:6bad51bc14384f17232171576c7980ea6acfb684b146a5a3b18a31e2d1bc6031",
    "ant-design__ant-design-54813": "sha256:e8eede4e86285212e1caf602b6b439b23350bf873c72f9b838d442e6aeac2787",
}

PACKAGE_DIR = Path(__file__).parent
SHARED_TEST_FILES = ("test.sh", "grade.sh")  # PMX-5

# PMX-7: every image keeps the repo in /testbed, as upstream's runner assumes.
GIT = "git -c safe.directory='*'"
# Files untracked at the start come with the image and are in the verifier's fresh container too; as part of the
# patch they would make it fail to apply. A repo-local identity lets the agent's `git commit` work.
HEALTHCHECK = (
    f"cd /testbed && {GIT} config user.name agent && {GIT} config user.email agent@localhost && "
    f"{GIT} ls-files --others --exclude-standard | sed 's|^|/|' >> .git/info/exclude && "
    # PMX-7: the start as the image ships it; some images ship tracked files changed against the base.
    f'start=$({GIT} stash create) && {GIT} update-ref refs/start "${{start:-HEAD}}"'
)
HEALTHCHECK_TIMEOUT_SEC = 300.0  # PMX-7: Harbor's 30 s default timed out when several containers started at once
COLLECT_TIMEOUT_SEC = 300.0
# PMX-5: the oracle applies the gold patch as upstream's runner applies any patch:
# https://huggingface.co/datasets/swe-bench-promax/SWE-Bench-ProMax/blob/e661ecbfd2286cd61016ca1a096b17e1d39a7629/src/evaluation/test_run.py#L271
SOLVE_SH = "#!/bin/bash\ncd /testbed\ngit apply -v /solution/solution.patch || patch -p1 < /solution/solution.patch\n"
# PMX-9: upstream's DOCKER_ENV and its parallelism bounds for 4 CPUs:
# https://huggingface.co/datasets/swe-bench-promax/SWE-Bench-ProMax/blob/e661ecbfd2286cd61016ca1a096b17e1d39a7629/src/evaluation/test_run.py#L19-L60
VERIFIER_ENV = {
    "PIP_NO_INDEX": "1",
    "UV_OFFLINE": "1",
    "CARGO_NET_OFFLINE": "true",
    "GOPROXY": "off",
    "GOSUMDB": "off",
    "npm_config_offline": "true",
    "pnpm_config_offline": "true",
    "YARN_ENABLE_NETWORK": "0",
    "COREPACK_ENABLE_DOWNLOAD_PROMPT": "0",
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "HF_DATASETS_OFFLINE": "1",
    "MAKEFLAGS": "-j2",
    "CMAKE_BUILD_PARALLEL_LEVEL": "2",
    "CTEST_PARALLEL_LEVEL": "2",
    "OMP_NUM_THREADS": "4",
    "OPENBLAS_NUM_THREADS": "4",
    "MKL_NUM_THREADS": "4",
}


@dataclass(frozen=True)
class Record:
    """One kept upstream record with its eval script, the fields the adapter uses (PMX-5)."""

    instance_id: str
    repo: str
    base_commit: str
    image_name: str
    problem_statement: str
    patch: str
    eval_script: str

    @property
    def docker_image(self) -> str:
        return f"{self.image_name}@{IMAGE_DIGESTS[self.instance_id]}"  # PMX-6


def file_url(base_url: str, name: str) -> str:
    return f"{base_url}/{REVISION}/{name}"


def fetch(dest: Path, base_url: str) -> tuple[Path, Path]:
    """The pinned v1 records and eval scripts (PREP-2), downloaded into ``dest``."""
    paths = []
    for name in (RECORDS_FILE, EVAL_FILE):
        url = file_url(base_url, name)
        path = dest / name
        try:
            urllib.request.urlretrieve(url, path)
        except (urllib.error.URLError, OSError) as exc:
            raise EvalHarnessError(f"{NAME}: downloading {url} failed ({exc})") from exc
        paths.append(path)
    return paths[0], paths[1]


def read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvalHarnessError(f"{NAME}: unreadable {path.name} ({exc})") from exc


def kept_record(number: int, raw: dict[str, object], eval_scripts: dict[str, object]) -> Record:
    """PMX-4: the shape the conversion and the grading assume; any other kept record fails prepare (PREP-6)."""
    instance_id = str(raw.get("instance_id"))
    name = f"{NAME}: record {number} ({instance_id})"
    for field in ("instance_id", "repo", "base_commit", "image_name", "working_dir", "problem_statement", "patch"):
        if not isinstance(raw.get(field), str) or not raw[field]:
            raise EvalHarnessError(f"{name}: {field} is not a non-empty string")
    if INSTANCE_ID.fullmatch(instance_id) is None:
        raise EvalHarnessError(f"{name}: instance_id doesn't match {INSTANCE_ID.pattern}")
    if BASE_COMMIT.fullmatch(str(raw["base_commit"])) is None:
        raise EvalHarnessError(f"{name}: base_commit is not 40 lowercase hex digits")
    if raw["image_name"] != f"{IMAGE_REPO}:{instance_id}":
        raise EvalHarnessError(f"{name}: image_name is not {IMAGE_REPO}:{instance_id}")
    if raw["working_dir"] != "/testbed":
        raise EvalHarnessError(f"{name}: working_dir is not /testbed")
    if instance_id not in IMAGE_DIGESTS:
        raise EvalHarnessError(f"{name}: no pinned image digest; the adapter needs updating")
    entry = eval_scripts.get(instance_id)
    script = entry.get("eval_script") if isinstance(entry, dict) else None
    if not isinstance(script, str) or EXIT_MARKER not in script:
        raise EvalHarnessError(f"{name}: no eval script with {EXIT_MARKER} in {EVAL_FILE}")
    return Record(
        instance_id=instance_id,
        repo=str(raw["repo"]),
        base_commit=str(raw["base_commit"]),
        image_name=str(raw["image_name"]),
        problem_statement=str(raw["problem_statement"]),
        patch=str(raw["patch"]),
        eval_script=script,
    )


def read_records(records_path: Path, eval_path: Path) -> list[Record]:
    """PMX-2, PMX-4: the TypeScript records, each checked, sorted by id."""
    raw_records = read_json(records_path)
    eval_scripts = read_json(eval_path)
    if not isinstance(raw_records, list) or not isinstance(eval_scripts, dict):
        raise EvalHarnessError(f"{NAME}: {RECORDS_FILE} is not a list or {EVAL_FILE} is not an object")
    records = []
    for number, raw in enumerate(raw_records):
        if not isinstance(raw, dict):
            raise EvalHarnessError(f"{NAME}: record {number} is not an object")
        if raw.get("language") != LANGUAGE:
            continue
        records.append(kept_record(number, raw, eval_scripts))
    ids = [r.instance_id for r in records]
    for instance_id in ids:
        if ids.count(instance_id) > 1:
            raise EvalHarnessError(f"{NAME}: instance_id {instance_id} occurs twice")
    return sorted(records, key=lambda r: r.instance_id)


def build(files: tuple[Path, Path], out: Path) -> list[Task]:
    """Check every kept record (PMX-4), then write one task dir per record into ``out`` (PMX-5)."""
    records = read_records(*files)
    out.mkdir(parents=True)
    tasks = []
    for record in records:
        write_task(record, out / record.instance_id)
        tasks.append(Task(id=record.instance_id, stratum=record.repo))  # PMX-10
    return tasks


def write_text(path: Path, text: str) -> None:
    # PREP-15: newline="\n" writes the text byte-exact, so upstream's line endings survive.
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def write_task(record: Record, task_dir: Path) -> None:
    """PMX-5: the task dir of one record."""
    write_text(task_dir / "instruction.md", record.problem_statement)
    write_text(task_dir / "environment" / "Dockerfile", f"FROM {record.docker_image}\n")
    write_text(task_dir / "task.toml", task_toml(record))
    write_text(task_dir / "solution" / "solution.patch", record.patch)
    write_text(task_dir / "solution" / "solve.sh", SOLVE_SH)
    write_text(task_dir / "tests" / "eval.sh", record.eval_script)
    for name in SHARED_TEST_FILES:
        shutil.copyfile(PACKAGE_DIR / name, task_dir / "tests" / name)
    (task_dir / "solution" / "solve.sh").chmod(0o755)
    (task_dir / "tests" / "test.sh").chmod(0o755)


def task_toml(record: Record) -> str:
    """PMX-6, 7, 9."""
    doc = tomlkit.document()
    doc["schema_version"] = "1.4"
    doc["task"] = {"name": f"swe-bench-promax/{record.instance_id}"}
    doc["metadata"] = {"repo": record.repo, "base_commit": record.base_commit}

    verifier = tomlkit.table()
    # PMX-9: upstream grades with --network none:
    # https://huggingface.co/datasets/swe-bench-promax/SWE-Bench-ProMax/blob/e661ecbfd2286cd61016ca1a096b17e1d39a7629/src/evaluation/test_run.py#L12
    verifier["network_mode"] = "no-network"
    verifier["environment_mode"] = "separate"  # PMX-8
    verifier["timeout_sec"] = 3000.0
    verifier["env"] = VERIFIER_ENV
    collect = tomlkit.aot()
    collect.append({"command": collect_command(), "timeout_sec": COLLECT_TIMEOUT_SEC})
    verifier["collect"] = collect
    doc["verifier"] = verifier

    doc["agent"] = {"network_mode": "no-network", "timeout_sec": 5400.0}  # PMX-9, D32

    environment = tomlkit.table()
    environment["network_mode"] = "no-network"
    environment["build_timeout_sec"] = 1800.0
    environment["docker_image"] = record.docker_image
    environment["os"] = "linux"
    # PMX-9: upstream's caps of the grading container:
    # https://huggingface.co/datasets/swe-bench-promax/SWE-Bench-ProMax/blob/e661ecbfd2286cd61016ca1a096b17e1d39a7629/src/evaluation/test_run.py#L15-L16
    environment["cpus"] = 4
    environment["memory_mb"] = 12288
    environment["healthcheck"] = {"command": HEALTHCHECK, "timeout_sec": HEALTHCHECK_TIMEOUT_SEC}
    doc["environment"] = environment
    return tomlkit.dumps(doc)


def collect_command() -> str:
    # PMX-7: staged against the start, so uncommitted work and commits both count.
    # PMX-7: renamed only once complete, so a failed or cut-off hook leaves no patch for the verifier to miss.
    return (
        f"cd /testbed && mkdir -p /logs/artifacts && "
        f"{GIT} add -A && {GIT} diff --cached --binary refs/start > /logs/artifacts/model.patch.tmp && "
        "mv /logs/artifacts/model.patch.tmp /logs/artifacts/model.patch"
    )
