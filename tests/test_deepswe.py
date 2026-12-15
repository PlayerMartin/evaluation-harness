import json
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest

from evalharness import EvalHarnessError
from evalharness.benchmarks.deepswe import adapter
from evalharness.dataset import read_index, read_split
from evalharness.prepare import prepare

FAKE_HARBOR_DOWNLOAD = Path(__file__).with_name("fake_harbor_download.py")
NAME = adapter.NAME
BASE = "0123456789abcdef0123456789abcdef01234567"
TEST_FILES = {"Dockerfile": "FROM task-image\n", "config.json": "{}\n", "grader.py": "print('grade')\n"}
TEST_FILES |= {"test.patch": "diff --git a/t b/t\n", "test.sh": "#!/bin/bash\npython3 /tests/grader.py grade\n"}

UPSTREAM_TOML = """\
schema_version = "1.3"
artifacts = ["/logs/artifacts/model.patch"]
[task]
name = "datacurve/{id}"
[metadata]
task_id = "{id}"
category = "feature_request"
language = "{language}"
repository_url = "https://github.com/example/{id}"
base_commit_hash = "{base}"
[verifier]
network_mode = "no-network"
environment_mode = "separate"
timeout_sec = 1800.0

[verifier.env]
[verifier.environment]
build_timeout_sec = 1800.0
cpus = 2
memory_mb = 8192
storage_mb = 20480

[[verifier.collect]]
command = "cd /app && git diff --binary {base} HEAD > /logs/artifacts/model.patch"
timeout_sec = 300.0

[agent]
network_mode = "no-network"
timeout_sec = 5400.0
[environment]
docker_image = "public.ecr.aws/example:{id}"
os = "linux"
cpus = 2
memory_mb = 8192
storage_mb = 20480
gpus = 0
mcp_servers = []

[environment.env]
[solution.env]
"""

# DSW-2: kept languages with the kept counts; the mislabelled and dropped tasks and other languages are filtered out.
TS_IDS = [f"ts-task-{i:02d}" for i in range(32)]
JS_IDS = [f"js-task-{i:02d}" for i in range(5)]
OTHER_IDS = {"go-task-00": "go", "go-task-01": "go", "py-task-00": "python"}


def write_task(dataset: Path, task_id: str, language: str, toml: str = UPSTREAM_TOML) -> None:
    task = dataset / task_id
    (task / "tests").mkdir(parents=True, exist_ok=True)
    (task / "task.toml").write_text(
        toml.format(id=task_id, language=language, base=BASE), encoding="utf-8", newline="\n"
    )
    (task / "instruction.md").write_text(f"Build {task_id}\n", encoding="utf-8", newline="\n")
    for name, text in TEST_FILES.items():
        (task / "tests" / name).write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def registry(tmp_path: Path) -> Path:
    """The fixture dir of the fake Harbor download: what `datacurve/deep-swe-1-1` contains, in miniature."""
    dataset = tmp_path / "registry" / "deep-swe-1-1"
    for task_id in TS_IDS + sorted(adapter.MISLABELLED) + sorted(adapter.DROPPED):
        write_task(dataset, task_id, "typescript")
    for task_id in JS_IDS:
        write_task(dataset, task_id, "javascript")
    for task_id, language in OTHER_IDS.items():
        # Other languages are filtered out before the shape check (DSW-7 covers kept tasks only).
        write_task(dataset, task_id, language, UPSTREAM_TOML.replace('schema_version = "1.3"', ""))
    return dataset.parent


def run_prepare(registry: Path, datasets: Path) -> str:
    return prepare(NAME, datasets, [sys.executable, str(FAKE_HARBOR_DOWNLOAD), str(registry)])


def tree_bytes(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_fresh(registry: Path, tmp_path: Path) -> None:
    """PREP-5, PREP-7, PREP-15, DSW-1..4, DSW-9, SPLIT-9: the pinned dataset is downloaded; 37 TS/JS tasks kept,
    mislabelled, dropped and other languages filtered out; split 12 dev / 25 eval by language; LF only."""
    datasets = tmp_path / "datasets"
    summary = run_prepare(registry, datasets)
    assert summary.startswith("prepared deepswe: 37 tasks (12 dev, 25 eval)")
    refs = (tmp_path / "download-refs.txt").read_text(encoding="utf-8").splitlines()
    assert refs == [f"{adapter.REGISTRY_DATASET}@{adapter.DIGEST}"]
    dataset = datasets / NAME
    ids = read_index(dataset)
    assert ids == sorted(TS_IDS + JS_IDS)
    rows = [json.loads(line) for line in (dataset / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {row["id"]: row["stratum"] for row in rows} == {t: "typescript" for t in TS_IDS} | {
        t: "javascript" for t in JS_IDS
    }
    split = read_split(dataset)
    assert split.dev_fraction == 0.3 and (len(split.dev), len(split.eval)) == (12, 25)
    assert sum(t.startswith("ts-") for t in split.dev) == 10 and sum(t.startswith("js-") for t in split.dev) == 2
    assert '"dev_fraction": 0.3' in (dataset / "split.json").read_text(encoding="utf-8")
    assert [path for path, data in tree_bytes(dataset).items() if b"\r\n" in data] == []
    assert [p.name for p in datasets.iterdir()] == [NAME]  # no staging dir left behind


def test_transform(registry: Path, tmp_path: Path) -> None:
    """DSW-5, DSW-6, DSW-8: healthcheck excludes untracked files and sets a git identity; one collect hook diffs
    the staged work against the base sha, renamed into place once complete; no declared artifacts; test.sh gets the missing-patch line after
    its shebang; everything else, other tests and instruction included, as upstream."""
    datasets = tmp_path / "datasets"
    run_prepare(registry, datasets)
    task_id = TS_IDS[0]
    task = datasets / NAME / "tasks" / task_id
    text = (task / "task.toml").read_text(encoding="utf-8")
    doc = tomllib.loads(text)  # still valid TOML for any parser, not just tomlkit
    healthcheck = doc["environment"]["healthcheck"]["command"]
    assert healthcheck.startswith("cd /app && ")
    assert "config user.name agent && " in healthcheck and "config user.email agent@localhost && " in healthcheck
    assert healthcheck.endswith("ls-files --others --exclude-standard | sed 's|^|/|' >> .git/info/exclude")
    assert doc["environment"]["healthcheck"]["timeout_sec"] == 300.0
    [collect] = doc["verifier"]["collect"]
    assert collect["command"].endswith(
        f"add -A && git -c safe.directory='*' diff --cached --binary {BASE} > /logs/artifacts/model.patch.tmp && "
        "mv /logs/artifacts/model.patch.tmp /logs/artifacts/model.patch"
    )
    assert collect["timeout_sec"] == 300.0
    upstream = tomllib.loads(UPSTREAM_TOML.format(id=task_id, language="typescript", base=BASE))
    assert doc["artifacts"] == []
    del doc["environment"]["healthcheck"], doc["verifier"]["collect"], upstream["verifier"]["collect"]
    del doc["artifacts"], upstream["artifacts"]
    assert doc == upstream
    upstream_task = registry / "deep-swe-1-1" / task_id
    test_sh = (task / "tests" / "test.sh").read_text(encoding="utf-8")
    upstream_test_sh = (upstream_task / "tests" / "test.sh").read_text(encoding="utf-8")
    assert test_sh == "#!/bin/bash\n" + adapter.MISSING_PATCH + upstream_test_sh.removeprefix("#!/bin/bash\n")
    ours, upstream_tests = tree_bytes(task / "tests"), tree_bytes(upstream_task / "tests")
    del ours["test.sh"], upstream_tests["test.sh"]
    assert ours == upstream_tests
    assert (task / "instruction.md").read_bytes() == (upstream_task / "instruction.md").read_bytes()


@pytest.mark.parametrize(
    ("change", "kept_language"),
    [
        (lambda toml: toml.replace('environment_mode = "separate"', 'environment_mode = "shared"'), "typescript"),
        (lambda toml: toml.replace('schema_version = "1.3"', 'schema_version = "1.4"'), "javascript"),
        (lambda toml: toml.replace('base_commit_hash = "{base}"', 'base_commit_hash = "main"'), "typescript"),
        (lambda toml: toml + '[environment.healthcheck]\ncommand = "true"\n', "typescript"),
        (lambda toml: toml.replace('artifacts = ["/logs/artifacts/model.patch"]', "artifacts = []"), "typescript"),
        (
            lambda toml: toml.replace(
                "[[verifier.collect]]", "[[verifier.collect]]\ncommand = 'x'\n[[verifier.collect]]"
            ),
            "typescript",
        ),
    ],
)
def test_shape_change(registry: Path, tmp_path: Path, change: Callable[[str], str], kept_language: str) -> None:
    """PREP-6, PREP-10, DSW-7: a kept task of unexpected shape fails prepare, naming it; no dataset written."""
    odd = TS_IDS[3] if kept_language == "typescript" else JS_IDS[1]
    write_task(registry / "deep-swe-1-1", odd, kept_language, change(UPSTREAM_TOML))
    datasets = tmp_path / "datasets"
    with pytest.raises(EvalHarnessError, match=f"task {odd} has an unexpected shape"):
        run_prepare(registry, datasets)
    assert list(datasets.iterdir()) == []


def test_short_base_commit(registry: Path, tmp_path: Path) -> None:
    """DSW-5, DSW-7: a 7-hex base commit (as eicrud-keyset-pagination-cursor has) is kept and used by the collect
    hook."""
    task_id = TS_IDS[2]
    write_task(registry / "deep-swe-1-1", task_id, "typescript", UPSTREAM_TOML.replace("{base}", "68dafce"))
    datasets = tmp_path / "datasets"
    run_prepare(registry, datasets)
    doc = tomllib.loads((datasets / NAME / "tasks" / task_id / "task.toml").read_text(encoding="utf-8"))
    [collect] = doc["verifier"]["collect"]
    assert "diff --cached --binary 68dafce > /logs/artifacts/model.patch" in collect["command"]


def test_test_sh_shebang(registry: Path, tmp_path: Path) -> None:
    """PREP-6, DSW-7: a kept task whose test.sh doesn't start with `#!/bin/bash` fails prepare, naming it."""
    test_sh = registry / "deep-swe-1-1" / JS_IDS[0] / "tests" / "test.sh"
    test_sh.write_text("#!/bin/sh\npython3 /tests/grader.py grade\n", encoding="utf-8", newline="\n")
    with pytest.raises(EvalHarnessError, match=f"task {JS_IDS[0]} has an unexpected shape"):
        run_prepare(registry, tmp_path / "datasets")


def test_test_files_change(registry: Path, tmp_path: Path) -> None:
    """PREP-6, DSW-7: a kept task whose tests/ lacks grader.py fails prepare, naming it."""
    (registry / "deep-swe-1-1" / JS_IDS[0] / "tests" / "grader.py").unlink()
    with pytest.raises(EvalHarnessError, match=f"task {JS_IDS[0]} has an unexpected shape"):
        run_prepare(registry, tmp_path / "datasets")


def test_no_language(registry: Path, tmp_path: Path) -> None:
    """PREP-6, DSW-4: a task without [metadata] language fails prepare, naming it."""
    write_task(registry / "deep-swe-1-1", "mystery-task", "", UPSTREAM_TOML.replace('language = "{language}"\n', ""))
    with pytest.raises(EvalHarnessError, match="task mystery-task has no \\[metadata\\] language"):
        run_prepare(registry, tmp_path / "datasets")


def test_wrong_count(registry: Path, tmp_path: Path) -> None:
    """PREP-5, DSW-3: the filter keeps a different number -> fails reporting expected and actual."""
    write_task(registry / "deep-swe-1-1", "ts-task-extra", "typescript")
    with pytest.raises(EvalHarnessError, match="expected 37 tasks, the adapter kept 38"):
        run_prepare(registry, tmp_path / "datasets")


def test_download_fails(tmp_path: Path) -> None:
    """DSW-1, PREP-10: Harbor can't download the pinned dataset -> prepare fails naming it; no dataset written."""
    (tmp_path / "registry").mkdir()
    datasets = tmp_path / "datasets"
    with pytest.raises(EvalHarnessError, match="downloading datacurve/deep-swe-1-1@sha256:5affcd"):
        run_prepare(tmp_path / "registry", datasets)
    assert list(datasets.iterdir()) == []
