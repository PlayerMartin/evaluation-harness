import json
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from evalharness import EvalHarnessError
from evalharness.benchmarks.swe_bench_promax import adapter
from evalharness.dataset import read_index, read_split
from evalharness.prepare import prepare

NAME = adapter.NAME
BASE = "0123456789abcdef0123456789abcdef01234567"
# PMX-2: the kept ids are the pinned ones; a fake record per id, in its real repo.
TS_IDS = sorted(adapter.IMAGE_DIGESTS)
OTHER = {"astral-sh__ruff-20041": "rust", "golang__go-1": "go"}
# A POSIX bash runs grade.sh; on Windows, System32\bash.exe is the WSL launcher, not a shell for these files.
BASH = shutil.which("bash")
NO_BASH = BASH is None or "system32" in BASH.lower()


def repo_of(instance_id: str) -> str:
    return "angular/angular" if instance_id.startswith("angular__") else "ant-design/ant-design"


def record(instance_id: str, language: str = "typescript", **changes: object) -> dict[str, object]:
    row: dict[str, object] = {
        "instance_id": instance_id,
        "repo": repo_of(instance_id),
        "language": language,
        "problem_statement": f"Refactor {instance_id} — résumé\n",
        "hints_text": "not given to the agent",
        "base_commit": BASE,
        "environment_setup_commit": BASE,
        "patch": "diff --git a/src/a.ts b/src/a.ts\r\n",
        "test_patch": "diff --git a/test/a.spec.ts b/test/a.spec.ts\n",
        "image_name": f"key4127/refactor-dockerhub:{instance_id}",
        "working_dir": "/testbed",
        "created_at": 1736899200,
    }
    return row | changes


def eval_script(instance_id: str) -> str:
    return f'#!/bin/bash\ncd /testbed\npnpm test {instance_id}\necho "OMNIGRIL_EXIT_CODE=$?"\n'


def write_files(hf: Path, records: list[dict[str, object]]) -> None:
    root = hf / adapter.REVISION
    root.mkdir(parents=True, exist_ok=True)
    scripts = {
        str(r["instance_id"]): {"instance_id": r["instance_id"], "eval_script": eval_script(str(r["instance_id"]))}
        for r in records
    }
    (root / adapter.RECORDS_FILE).write_text(json.dumps(records), encoding="utf-8", newline="\n")
    (root / adapter.EVAL_FILE).write_text(json.dumps(scripts), encoding="utf-8", newline="\n")


@pytest.fixture
def hf(tmp_path: Path) -> Path:
    """The pinned Hugging Face revision in miniature: the v1 records and eval scripts under <base>/<revision>/."""
    hf = tmp_path / "hf"
    records = [record(i) for i in TS_IDS] + [record(i, language) for i, language in OTHER.items()]
    write_files(hf, records)
    return hf


def run_prepare(hf: Path, datasets: Path) -> str:
    return prepare(NAME, datasets, ["harbor"], promax_base_url=hf.as_uri())


def tree_bytes(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_fresh(hf: Path, tmp_path: Path) -> None:
    """PREP-5, PREP-7, PREP-15, PMX-1..3, PMX-5, PMX-10: both pinned files read; 28 TS tasks, other languages left
    out; split 9 dev / 19 eval by repo; the files of PMX-5, text byte-exact."""
    datasets = tmp_path / "datasets"
    summary = run_prepare(hf, datasets)
    assert summary.startswith("prepared swe-bench-promax: 28 tasks (9 dev, 19 eval)")
    dataset = datasets / NAME
    assert read_index(dataset) == TS_IDS
    rows = [json.loads(line) for line in (dataset / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {row["id"]: row["stratum"] for row in rows} == {i: repo_of(i) for i in TS_IDS}
    split = read_split(dataset)
    assert (len(split.dev), len(split.eval)) == (9, 19)
    assert len([i for i in split.dev if i.startswith("ant-design__")]) == 1

    task_id = TS_IDS[0]
    task = dataset / "tasks" / task_id
    assert sorted(tree_bytes(task)) == [
        "environment/Dockerfile",
        "instruction.md",
        "solution/solution.patch",
        "solution/solve.sh",
        "task.toml",
        "tests/eval.sh",
        "tests/grade.sh",
        "tests/test.sh",
    ]
    assert (task / "instruction.md").read_text(encoding="utf-8") == f"Refactor {task_id} — résumé\n"
    assert (task / "solution" / "solution.patch").read_bytes() == b"diff --git a/src/a.ts b/src/a.ts\r\n"
    assert (task / "tests" / "eval.sh").read_text(encoding="utf-8") == eval_script(task_id)
    digest = adapter.IMAGE_DIGESTS[task_id]
    dockerfile = (task / "environment" / "Dockerfile").read_text(encoding="utf-8")
    assert dockerfile == f"FROM key4127/refactor-dockerhub:{task_id}@{digest}\n"
    for name in adapter.SHARED_TEST_FILES:
        assert (task / "tests" / name).read_bytes() == (adapter.PACKAGE_DIR / name).read_bytes()
    assert [p.name for p in datasets.iterdir()] == [NAME]  # no staging dir left behind


def test_task_toml(hf: Path, tmp_path: Path) -> None:
    """PMX-6, PMX-7, PMX-9: pinned image, healthcheck, collect against the start, resources, timeouts, network and
    upstream's verifier env."""
    datasets = tmp_path / "datasets"
    run_prepare(hf, datasets)
    task_id = TS_IDS[0]
    doc = tomllib.loads((datasets / NAME / "tasks" / task_id / "task.toml").read_text(encoding="utf-8"))
    environment = doc["environment"]
    assert environment["docker_image"] == f"key4127/refactor-dockerhub:{task_id}@{adapter.IMAGE_DIGESTS[task_id]}"
    assert (environment["cpus"], environment["memory_mb"], environment["network_mode"]) == (4, 12288, "no-network")
    assert environment["healthcheck"]["command"].startswith("cd /testbed && ")
    assert ">> .git/info/exclude && " in environment["healthcheck"]["command"]
    assert environment["healthcheck"]["command"].endswith(
        "stash create) && git -c safe.directory='*' update-ref refs/start \"${start:-HEAD}\""
    )
    assert environment["healthcheck"]["timeout_sec"] == 300.0
    verifier = doc["verifier"]
    assert (verifier["environment_mode"], verifier["network_mode"], verifier["timeout_sec"]) == (
        "separate",
        "no-network",
        3000.0,
    )
    assert verifier["env"]["npm_config_offline"] == "true" and verifier["env"]["MAKEFLAGS"] == "-j2"
    [collect] = verifier["collect"]
    assert collect["command"].endswith(
        "diff --cached --binary refs/start > /logs/artifacts/model.patch.tmp && "
        "mv /logs/artifacts/model.patch.tmp /logs/artifacts/model.patch"
    )
    assert doc["agent"] == {"network_mode": "no-network", "timeout_sec": 5400.0}
    assert doc["metadata"] == {"repo": repo_of(task_id), "base_commit": BASE}


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"base_commit": "194b411"}, "base_commit is not 40 lowercase hex digits"),
        ({"image_name": "other/image:tag"}, "image_name is not key4127/refactor-dockerhub:"),
        ({"working_dir": "/app"}, "working_dir is not /testbed"),
        ({"problem_statement": ""}, "problem_statement is not a non-empty string"),
    ],
)
def test_bad_record(hf: Path, tmp_path: Path, changes: dict[str, object], message: str) -> None:
    """PREP-6, PREP-10, PMX-4: a kept record of unexpected shape fails prepare, naming it; no dataset written."""
    odd = TS_IDS[2]
    records = [record(i) | (changes if i == odd else {}) for i in TS_IDS]
    write_files(hf, records)
    datasets = tmp_path / "datasets"
    with pytest.raises(EvalHarnessError, match=f"\\({odd}\\): {message}"):
        run_prepare(hf, datasets)
    assert list(datasets.iterdir()) == []


def test_eval_script_without_marker(hf: Path, tmp_path: Path) -> None:
    """PREP-6, PMX-4: an eval script without OMNIGRIL_EXIT_CODE fails prepare, naming the record."""
    path = hf / adapter.REVISION / adapter.EVAL_FILE
    scripts = json.loads(path.read_text(encoding="utf-8"))
    scripts[TS_IDS[1]]["eval_script"] = "#!/bin/bash\npnpm test\n"
    path.write_text(json.dumps(scripts), encoding="utf-8", newline="\n")
    with pytest.raises(EvalHarnessError, match=f"\\({TS_IDS[1]}\\): no eval script with OMNIGRIL_EXIT_CODE"):
        run_prepare(hf, tmp_path / "datasets")


def test_unpinned_image(hf: Path, tmp_path: Path) -> None:
    """PMX-4, PMX-6: a TS record without a pinned digest fails prepare, naming it."""
    records = [record(i) for i in TS_IDS] + [record("angular__angular-99999")]
    write_files(hf, records)
    with pytest.raises(EvalHarnessError, match="angular__angular-99999\\): no pinned image digest"):
        run_prepare(hf, tmp_path / "datasets")


def test_wrong_count(hf: Path, tmp_path: Path) -> None:
    """PREP-5, PMX-3: one TS record fewer -> fails reporting expected and actual."""
    write_files(hf, [record(i) for i in TS_IDS[1:]])
    with pytest.raises(EvalHarnessError, match="expected 28 tasks, the adapter kept 27"):
        run_prepare(hf, tmp_path / "datasets")


def test_download_fails(tmp_path: Path) -> None:
    """PMX-1, PREP-10: the pinned files are unreachable -> prepare fails naming the URL; no dataset written."""
    datasets = tmp_path / "datasets"
    with pytest.raises(EvalHarnessError, match=f"downloading .*{adapter.REVISION}/{adapter.RECORDS_FILE} failed"):
        run_prepare(tmp_path / "missing", datasets)
    assert list(datasets.iterdir()) == []


def grade(tmp_path: Path, stdout: str, stderr: str, rc: int) -> str:
    (tmp_path / "out.txt").write_text(stdout, encoding="utf-8", newline="\n")
    (tmp_path / "err.txt").write_text(stderr, encoding="utf-8", newline="\n")
    script = (adapter.PACKAGE_DIR / "grade.sh").as_posix()
    command = [str(BASH), script, (tmp_path / "out.txt").as_posix(), (tmp_path / "err.txt").as_posix(), str(rc)]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()


@pytest.mark.skipif(NO_BASH, reason="needs a POSIX bash")
def test_graded(tmp_path: Path) -> None:
    """PMX-8: grade.sh decides as upstream's analyze_test_output."""
    assert grade(tmp_path, "tests ok\nOMNIGRIL_EXIT_CODE=0\n", "", 0) == "1"
    assert grade(tmp_path, "OMNIGRIL_EXIT_CODE=1\n", "", 1) == "0"
    assert grade(tmp_path, "OMNIGRIL_EXIT_CODE=0\n", "", 1) == "0"  # the exit code must be 0 too
    assert grade(tmp_path, "no marker\n", "", 0) == "1"
    assert grade(tmp_path, "no marker\n", "", 3) == "0"
    assert grade(tmp_path, "OMNIGRIL_TEST_PATCH_APPLY_FAILED=1\nOMNIGRIL_EXIT_CODE=0\n", "", 0) == "0"
    assert grade(tmp_path, "", "+ echo OMNIGRIL_EXIT_CODE=0\n", 0) == "1"  # a marker only on stderr counts
    # stdout's marker wins over stderr's, as upstream searches stdout + "\n" + stderr
    assert grade(tmp_path, "OMNIGRIL_EXIT_CODE=1\n", "+ echo OMNIGRIL_EXIT_CODE=0\n", 0) == "0"
    assert grade(tmp_path, "OMNIGRIL_EXIT_CODE=0 \r\n", "", 0) == "1"  # trailing whitespace allowed
    assert grade(tmp_path, "OMNIGRIL_EXIT_CODE=0 done\n", "", 1) == "0"  # not at a line end: no marker
