import json
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest

from evalharness import EvalHarnessError
from evalharness.benchmarks.swe_rebench_07_2026 import adapter
from evalharness.dataset import read_index, read_split
from evalharness.prepare import prepare

FAKE_HARBOR_DOWNLOAD = Path(__file__).with_name("fake_harbor_download.py")
NAME = adapter.NAME
BASE = "0123456789abcdef0123456789abcdef01234567"
UPSTREAM_TEST_SH = "#!/bin/bash\ngit checkout base test/a.test.ts\npython3 parser.py\n"

UPSTREAM_TOML = """\
schema_version = "1.3"
artifacts = []

[task]
name = "ibragim-badertdinov/{id}"
description = "SWE-rebench leaderboard — July 2026 task"

[verifier]
timeout_sec = 3000.0
collect = []

[verifier.env]
NODE_OPTIONS = "--dns-result-order=ipv4first"

[agent]
timeout_sec = 3000.0

[environment]
network_mode = "public"
build_timeout_sec = 1800.0
os = "linux"
cpus = 1
memory_mb = 4096
storage_mb = 10240
mcp_servers = []

[environment.env]

[solution.env]
"""

# SRB-2: the kept TypeScript tasks; other languages are filtered out.
TS_IDS = [f"org__ts-repo-{i:02d}" for i in range(22)]
OTHER_IDS = {"org__go-repo-0": "go", "org__rust-repo-0": "rust", "org__java-repo-0": "java"}
OTHER_ID = next(iter(OTHER_IDS))


def write_task(dataset: Path, task_id: str, language: str, toml: str = UPSTREAM_TOML, base: str = BASE) -> None:
    task = dataset / task_id
    for sub in ("tests", "environment", "solution"):
        (task / sub).mkdir(parents=True, exist_ok=True)
    (task / "task.toml").write_text(toml.format(id=task_id), encoding="utf-8", newline="\n")
    (task / "instruction.md").write_text(f"Fix {task_id}\n\n## Interface\n\nNone.\n", encoding="utf-8", newline="\n")
    (task / "environment" / "Dockerfile").write_text(
        f"FROM docker.io/x/{task_id}:v0.3.2\n", encoding="utf-8", newline="\n"
    )
    (task / "solution" / "solve.sh").write_text("#!/bin/bash\ngit apply x\n", encoding="utf-8", newline="\n")
    config = {"instance_id": task_id, "language": language, "base_commit": base, "FAIL_TO_PASS": "['t']"}
    (task / "tests" / "config.json").write_text(json.dumps(config), encoding="utf-8", newline="\n")
    (task / "tests" / "swan_log_parsers.py").write_text("PARSERS = {}\n", encoding="utf-8", newline="\n")
    (task / "tests" / "test.sh").write_text(UPSTREAM_TEST_SH, encoding="utf-8", newline="\n")


@pytest.fixture
def registry(tmp_path: Path) -> Path:
    """The fixture dir of the fake Harbor download: what `swe-rebench-07-2026` contains, in miniature."""
    dataset = tmp_path / "registry" / "swe-rebench-07-2026"
    for task_id in TS_IDS:
        write_task(dataset, task_id, "typescript")
    for task_id, language in OTHER_IDS.items():
        # Other languages are filtered out before the shape check (SRB-7 covers kept tasks only).
        write_task(dataset, task_id, language, UPSTREAM_TOML.replace('schema_version = "1.3"', ""))
    (dataset / "README.md").write_text("# SWE-rebench-07-2026\n", encoding="utf-8", newline="\n")
    return dataset.parent


def run_prepare(registry: Path, datasets: Path) -> str:
    return prepare(NAME, datasets, [sys.executable, str(FAKE_HARBOR_DOWNLOAD), str(registry)])


def tree_bytes(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_fresh(registry: Path, tmp_path: Path) -> None:
    """PREP-5, PREP-7, PREP-15, SRB-1..4, SRB-9: the pinned dataset is downloaded; 22 TS tasks kept, other languages
    filtered out; split 7 dev / 17 eval in one stratum; LF only."""
    datasets = tmp_path / "datasets"
    summary = run_prepare(registry, datasets)
    assert summary.startswith("prepared swe-rebench-07-2026: 22 tasks (7 dev, 15 eval)")
    refs = (tmp_path / "download-refs.txt").read_text(encoding="utf-8").splitlines()
    assert refs == [f"{adapter.REGISTRY_DATASET}@{adapter.DIGEST}"]
    dataset = datasets / NAME
    assert read_index(dataset) == TS_IDS
    rows = [json.loads(line) for line in (dataset / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {row["stratum"] for row in rows} == {"typescript"}
    split = read_split(dataset)
    assert split.dev_fraction == 0.3 and (len(split.dev), len(split.eval)) == (7, 15)
    assert [path for path, data in tree_bytes(dataset).items() if b"\r\n" in data] == []
    assert [p.name for p in datasets.iterdir()] == [NAME]  # no staging dir left behind


def test_transform(registry: Path, tmp_path: Path) -> None:
    """SRB-5, SRB-6, SRB-8: healthcheck and collect in the workdir against the start; separate public verifier; agent
    without network and with a 5400 s timeout, the verifier keeps upstream's (inherited) network; upstream test.sh kept unchanged behind the wrapper; everything else as upstream."""
    datasets = tmp_path / "datasets"
    run_prepare(registry, datasets)
    task_id = TS_IDS[0]
    task = datasets / NAME / "tasks" / task_id
    doc = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))
    healthcheck = doc["environment"]["healthcheck"]["command"]
    assert healthcheck.startswith("test -d .git && ")
    assert "config user.name agent && " in healthcheck and "config user.email agent@localhost && " in healthcheck
    assert "ls-files --others --exclude-standard | sed 's|^|/|' >> .git/info/exclude && " in healthcheck
    assert healthcheck.endswith("stash create) && git -c safe.directory='*' update-ref refs/start \"${start:-HEAD}\"")
    assert doc["environment"]["healthcheck"]["timeout_sec"] == 300.0
    [collect] = doc["verifier"]["collect"]
    assert collect["command"].endswith(
        "diff --cached --binary refs/start > /logs/artifacts/model.patch.tmp && "
        "mv /logs/artifacts/model.patch.tmp /logs/artifacts/model.patch"
    )
    assert collect["timeout_sec"] == 300.0
    assert doc["verifier"]["environment_mode"] == "separate"
    assert doc["agent"]["network_mode"] == "no-network"
    assert doc["agent"]["timeout_sec"] == 5400.0

    upstream = tomllib.loads(UPSTREAM_TOML.format(id=task_id))
    del doc["environment"]["healthcheck"], doc["verifier"]["collect"], upstream["verifier"]["collect"]
    del doc["verifier"]["environment_mode"], doc["agent"]["network_mode"]
    doc["agent"]["timeout_sec"] = 3000.0
    assert doc == upstream

    upstream_task = registry / "swe-rebench-07-2026" / task_id
    assert (task / "tests" / "upstream_test.sh").read_text(encoding="utf-8") == UPSTREAM_TEST_SH
    assert (task / "tests" / "test.sh").read_bytes() == adapter.TEST_WRAPPER.read_bytes()
    for name in ("instruction.md", "environment/Dockerfile", "solution/solve.sh", "tests/config.json"):
        assert (task / name).read_bytes() == (upstream_task / name).read_bytes()


@pytest.mark.parametrize(
    "change",
    [
        lambda toml: toml.replace("collect = []", 'collect = []\nenvironment_mode = "shared"'),
        lambda toml: toml.replace('schema_version = "1.3"', 'schema_version = "1.4"'),
        lambda toml: toml.replace("collect = []", ""),
        lambda toml: toml + '[environment.healthcheck]\ncommand = "true"\n',
    ],
)
def test_shape_change(registry: Path, tmp_path: Path, change: Callable[[str], str]) -> None:
    """PREP-6, PREP-10, SRB-7: a kept task of unexpected shape fails prepare, naming it; no dataset written."""
    odd = TS_IDS[3]
    write_task(registry / "swe-rebench-07-2026", odd, "typescript", change(UPSTREAM_TOML))
    datasets = tmp_path / "datasets"
    with pytest.raises(EvalHarnessError, match=f"task {odd} has an unexpected shape"):
        run_prepare(registry, datasets)
    assert list(datasets.iterdir()) == []


def test_short_base_commit(registry: Path, tmp_path: Path) -> None:
    """PREP-6, SRB-7: a base_commit that isn't 40 hex digits fails prepare, naming the task."""
    write_task(registry / "swe-rebench-07-2026", TS_IDS[1], "typescript", base="68dafce")
    with pytest.raises(EvalHarnessError, match=f"task {TS_IDS[1]} has an unexpected shape"):
        run_prepare(registry, tmp_path / "datasets")


def test_test_files_change(registry: Path, tmp_path: Path) -> None:
    """PREP-6, SRB-7: a kept task whose tests/ lacks the log parsers fails prepare, naming it."""
    (registry / "swe-rebench-07-2026" / TS_IDS[0] / "tests" / "swan_log_parsers.py").unlink()
    with pytest.raises(EvalHarnessError, match=f"task {TS_IDS[0]} has an unexpected shape"):
        run_prepare(registry, tmp_path / "datasets")


def test_no_language(registry: Path, tmp_path: Path) -> None:
    """PREP-6, SRB-4: a task without language in tests/config.json fails prepare, naming it."""
    config = registry / "swe-rebench-07-2026" / OTHER_ID / "tests" / "config.json"
    config.write_text(json.dumps({"instance_id": OTHER_ID}), encoding="utf-8", newline="\n")
    with pytest.raises(EvalHarnessError, match=f"task {OTHER_ID} has no language in tests/config.json"):
        run_prepare(registry, tmp_path / "datasets")


def test_wrong_count(registry: Path, tmp_path: Path) -> None:
    """PREP-5, SRB-3: the filter keeps a different number -> fails reporting expected and actual."""
    write_task(registry / "swe-rebench-07-2026", "org__ts-extra-0", "typescript")
    with pytest.raises(EvalHarnessError, match=r"expected 22 tasks, kept 23 \(0 excluded\)"):
        run_prepare(registry, tmp_path / "datasets")


def test_download_fails(tmp_path: Path) -> None:
    """SRB-1, PREP-10: Harbor can't download the pinned dataset -> prepare fails naming it; no dataset written."""
    (tmp_path / "registry").mkdir()
    datasets = tmp_path / "datasets"
    with pytest.raises(EvalHarnessError, match="downloading ibragim-badertdinov/swe-rebench-07-2026@sha256:727f5d"):
        run_prepare(tmp_path / "registry", datasets)
    assert list(datasets.iterdir()) == []
