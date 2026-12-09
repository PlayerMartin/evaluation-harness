import json
import shutil
import subprocess
from pathlib import Path

import pytest
import tomlkit

from evalharness import EvalHarnessError
from evalharness.benchmarks.swe_bench_pro_v2 import adapter
from evalharness.dataset import read_index, read_split, split_path, write_split
from evalharness.prepare import prepare
from evalharness.split import Split

NAME = adapter.NAME
SHA = "0123456789abcdef0123456789abcdef01234567"
# SBP-2 counts, plus repos the adapter must filter out.
REPO_SIZES = {"NodeBB__NodeBB": 38, "protonmail__webclients": 55, "element-hq__element-web": 52, "tutao__tutanota": 4}
OTHER_SIZES = {"ansible__ansible": 3, "flipt-io__flipt": 2}

UPSTREAM_TOML = """\
schema_version = "1.4"

[verifier]
timeout_sec = 3000.0
collect = []

[agent]
network_mode = "no-network"
timeout_sec = 3000.0

[environment]
docker_image = "ghcr.io/example:{id}"
cpus = 1
"""


def task_ids(sizes: dict[str, int]) -> list[str]:
    return [f"instance_{repo}-{SHA[:-3]}{i:03d}-vnan" for repo, n in sizes.items() for i in range(n)]


def write_upstream_task(tasks: Path, task_id: str, toml: str = UPSTREAM_TOML) -> None:
    task = tasks / task_id
    (task / "tests").mkdir(parents=True, exist_ok=True)
    (task / "task.toml").write_text(toml.format(id=task_id), encoding="utf-8")
    (task / "instruction.md").write_text(f"Fix {task_id}\n", encoding="utf-8")
    (task / "tests" / "test.sh").write_text("#!/bin/bash\necho upstream\n", encoding="utf-8")


def commit(repo: Path) -> str:
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
        cwd=repo,
        check=True,
    )
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def upstream(tmp_path: Path) -> Path:
    repo = tmp_path / "upstream"
    tasks = repo / adapter.TASKS_SUBDIR
    for task_id in task_ids(REPO_SIZES | OTHER_SIZES):
        write_upstream_task(tasks, task_id)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    return repo


def run_prepare(upstream: Path, datasets: Path) -> str:
    return prepare(NAME, datasets, ["harbor"], source_url=str(upstream), source_commit=commit(upstream).strip())


def tree_bytes(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_fresh(upstream: Path, tmp_path: Path) -> None:
    """PREP-5, PREP-7, PREP-11, SBP-2, SBP-9: tasks/, index.jsonl, split.json; index has the expected count."""
    datasets = tmp_path / "datasets"
    run_prepare(upstream, datasets)
    dataset = datasets / NAME
    ids = read_index(dataset)
    assert len(ids) == 149 and ids == sorted(ids)
    assert sorted(p.name for p in (dataset / "tasks").iterdir()) == ids
    rows = [json.loads(line) for line in (dataset / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {row["stratum"] for row in rows} == adapter.REPOS
    split = read_split(dataset)
    assert (len(split.dev), len(split.eval)) == (45, 104)
    dev_per_repo = {repo: sum(t.startswith(f"instance_{repo}-") for t in split.dev) for repo in REPO_SIZES}
    assert dev_per_repo == {
        "NodeBB__NodeBB": 11,
        "protonmail__webclients": 17,
        "element-hq__element-web": 16,
        "tutao__tutanota": 1,
    }
    assert [p.name for p in datasets.iterdir()] == [NAME]  # no staging dir left behind


def test_re_prepare(upstream: Path, tmp_path: Path) -> None:
    """PREP-9, PREP-10, PREP-11: prepare again -> tasks/ and index.jsonl byte-identical, split.json untouched."""
    datasets = tmp_path / "datasets"
    run_prepare(upstream, datasets)
    dataset = datasets / NAME
    tasks_before = tree_bytes(dataset / "tasks")
    index_before = (dataset / "index.jsonl").read_bytes()
    split_mtime = split_path(dataset).stat().st_mtime_ns
    (dataset / "tasks" / "stale-file").write_text("left over", encoding="utf-8")
    run_prepare(upstream, datasets)
    assert tree_bytes(dataset / "tasks") == tasks_before  # replaced completely, stale file gone
    assert (dataset / "index.jsonl").read_bytes() == index_before
    assert split_path(dataset).stat().st_mtime_ns == split_mtime


def test_windows_checkout(upstream: Path, tmp_path: Path) -> None:
    """PREP-15: no task file and no index line contains CRLF. On Windows this runs with Git's default
    core.autocrlf=true, which made every task file CRLF."""
    datasets = tmp_path / "datasets"
    run_prepare(upstream, datasets)
    dataset = datasets / NAME
    crlf = [path for path, data in tree_bytes(dataset).items() if b"\r\n" in data]
    assert crlf == []


def test_protected(upstream: Path, tmp_path: Path) -> None:
    """SPLIT-6: existing split.json -> prepare -> file unchanged, even if made with other parameters."""
    datasets = tmp_path / "datasets"
    run_prepare(upstream, datasets)
    dataset = datasets / NAME
    ids = read_index(dataset)
    write_split(dataset, Split(dev_fraction=0.5, seed=7, dev=tuple(ids[:10]), eval=tuple(ids[10:])))
    before = split_path(dataset).read_bytes()
    run_prepare(upstream, datasets)
    assert split_path(dataset).read_bytes() == before


def test_shape_change(upstream: Path, tmp_path: Path) -> None:
    """PREP-6, PREP-10, SBP-7: an upstream task the adapter doesn't expect -> fails naming it; no dataset written."""
    odd = task_ids(REPO_SIZES)[5]
    write_upstream_task(
        upstream / adapter.TASKS_SUBDIR, odd, UPSTREAM_TOML.replace("collect = []", 'environment_mode = "shared"')
    )
    datasets = tmp_path / "datasets"
    with pytest.raises(EvalHarnessError, match=odd):
        run_prepare(upstream, datasets)
    assert list(datasets.iterdir()) == []


def test_unexpected_task_id(upstream: Path, tmp_path: Path) -> None:
    """PREP-6, SBP-4: a task id not matching instance_<org>__<repo>-<sha> fails prepare, naming it."""
    write_upstream_task(upstream / adapter.TASKS_SUBDIR, "instance_NodeBB-no-sha")
    with pytest.raises(EvalHarnessError, match="instance_NodeBB-no-sha"):
        run_prepare(upstream, tmp_path / "datasets")


def test_wrong_count(upstream: Path, tmp_path: Path) -> None:
    """PREP-5: filter keeps a different number -> fails reporting expected and actual."""
    shutil.rmtree(upstream / adapter.TASKS_SUBDIR / task_ids(REPO_SIZES)[0])
    with pytest.raises(EvalHarnessError, match="expected 149 tasks, the adapter kept 148"):
        run_prepare(upstream, tmp_path / "datasets")


def test_split_drift_on_prepare(upstream: Path, tmp_path: Path) -> None:
    """SPLIT-7, PREP-10: split.json names a task the new index lacks -> prepare fails, old dataset untouched."""
    datasets = tmp_path / "datasets"
    run_prepare(upstream, datasets)
    dataset = datasets / NAME
    split = read_split(dataset)
    write_split(dataset, Split(split.dev_fraction, split.seed, split.dev, (*split.eval, "instance_gone__gone-x")))
    index_before = (dataset / "index.jsonl").read_bytes()
    with pytest.raises(EvalHarnessError, match="instance_gone__gone-x"):
        run_prepare(upstream, datasets)
    assert (dataset / "index.jsonl").read_bytes() == index_before


def test_transform(upstream: Path, tmp_path: Path) -> None:
    """SBP-5..8: healthcheck records refs/base, sets a git identity and excludes untracked files; collect hook diffs
    against refs/base; separate verifier; wrapper test.sh."""
    datasets = tmp_path / "datasets"
    run_prepare(upstream, datasets)
    task_id = task_ids(REPO_SIZES)[0]
    task = datasets / NAME / "tasks" / task_id
    doc = tomlkit.parse((task / "task.toml").read_text(encoding="utf-8")).unwrap()
    healthcheck = doc["environment"]["healthcheck"]["command"]
    assert "update-ref refs/base HEAD && " in healthcheck
    assert "config user.name agent && " in healthcheck and "config user.email agent@localhost && " in healthcheck
    assert healthcheck.endswith("ls-files --others --exclude-standard | sed 's|^|/|' >> .git/info/exclude")
    assert doc["verifier"]["environment_mode"] == "separate"
    [collect] = doc["verifier"]["collect"]
    assert "diff --cached --binary refs/base > /logs/artifacts/model.patch" in collect["command"]
    # SBP-8: everything else as upstream.
    upstream_doc = tomlkit.parse(UPSTREAM_TOML.format(id=task_id)).unwrap()
    del doc["environment"]["healthcheck"], doc["verifier"]["environment_mode"], doc["verifier"]["collect"]
    del upstream_doc["verifier"]["collect"]
    assert doc == upstream_doc
    assert (task / "instruction.md").read_text(encoding="utf-8") == f"Fix {task_id}\n"
    assert (task / "tests" / "upstream_test.sh").read_text(encoding="utf-8") == "#!/bin/bash\necho upstream\n"
    assert (task / "tests" / "test.sh").read_bytes() == adapter.TEST_WRAPPER.read_bytes()


def test_unknown_benchmark(tmp_path: Path) -> None:
    """PREP-1: one adapter per benchmark; any other name fails."""
    with pytest.raises(EvalHarnessError, match="Unknown benchmark 'swe-bench-pro'"):
        prepare("swe-bench-pro", tmp_path / "datasets", ["harbor"])
