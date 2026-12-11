import json
import subprocess
import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from evalharness import EvalHarnessError
from evalharness.benchmarks.swe_gen_js import adapter
from evalharness.dataset import read_index, read_split
from evalharness.prepare import prepare

NAME = adapter.NAME
UPSTREAM_TEST_SH = "#!/bin/bash\n\ncd /app/src\nnpx jest test/a.test.ts\n"
FIX_TS = "--- a/src/a.ts\n+++ b/src/a.ts\n@@ -1 +1 @@\n-old\n+new\n"

UPSTREAM_TOML = """\
version = "1.0"

[metadata]
difficulty = "medium"
category = "bugfix"
tags = [ "{language}", "library", "x",]

[verifier]
timeout_sec = 600.0

[agent]
timeout_sec = 600.0

[environment]
build_timeout_sec = 600.0
cpus = 1
memory_mb = 2048
storage_mb = 10240
gpus = 0
allow_internet = true

[verifier.env]

[solution.env]
"""

# SGJ-2: the kept tasks, by language.
TS_IDS = [f"org__ts-repo-{i}" for i in range(408)]
JS_IDS = [f"org__js-repo-{i}" for i in range(358)]
KEPT_IDS = sorted(TS_IDS + JS_IDS)
# SGJ-2: one task per drop rule; each has an odd shape too, so the filter must come before the shape check.
DROPPED = {
    "biomejs__biome-1": ("rust", "--- a/src/a.rs\n+++ b/src/a.rs\n"),
    "org__lua-only-1": ("typescript", "--- a/src/a.lua\n+++ b/src/a.lua\n"),
    "sindresorhus__execa-752": ("javascript", FIX_TS),
    "org__lockfile-1": ("typescript", FIX_TS + "--- a/yarn.lock\n+++ b/yarn.lock\n"),
}


def write_task(tasks: Path, task_id: str, language: str, toml: str = UPSTREAM_TOML, fix: str = FIX_TS) -> None:
    task = tasks / task_id
    for sub in ("tests", "environment", "solution"):
        (task / sub).mkdir(parents=True, exist_ok=True)
    (task / "task.toml").write_text(toml.format(language=language), encoding="utf-8", newline="\n")
    (task / "instruction.md").write_text(f"Fix {task_id}\n", encoding="utf-8", newline="\n")
    (task / "environment" / "Dockerfile").write_text("FROM ubuntu:24.04\n", encoding="utf-8", newline="\n")
    (task / "environment" / "bug.patch").write_text(FIX_TS, encoding="utf-8", newline="\n")
    (task / "solution" / "fix.patch").write_text(fix, encoding="utf-8", newline="\n")
    (task / "solution" / "solve.sh").write_text("#!/bin/bash\npatch -p1 < x\n", encoding="utf-8", newline="\n")
    (task / "tests" / "test.sh").write_text(UPSTREAM_TEST_SH, encoding="utf-8", newline="\n")


def commit(repo: Path) -> str:
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
        cwd=repo,
        check=True,
    )
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout


@pytest.fixture(scope="session")
def pristine_upstream(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    """The upstream repo, in miniature: kept tasks, dropped tasks and the unused skip list. Built once: SGJ-3 needs
    all 766 kept tasks, thousands of files, which is slow to write and commit per test on Windows."""
    repo = tmp_path_factory.mktemp("swe-gen-js") / "upstream"
    tasks = repo / adapter.TASKS_SUBDIR
    for task_id in TS_IDS:
        write_task(tasks, task_id, "typescript")
    for task_id in JS_IDS:
        write_task(tasks, task_id, "javascript")
    for task_id, (language, fix) in DROPPED.items():
        write_task(tasks, task_id, language, UPSTREAM_TOML.replace('version = "1.0"', ""), fix)
    (tasks / "release_skip_list.txt").write_text(f"{TS_IDS[0]}/\n", encoding="utf-8", newline="\n")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    return repo, commit(repo).strip()


@pytest.fixture
def upstream(pristine_upstream: tuple[Path, str]) -> Iterator[Path]:
    """The shared upstream repo; a test's changes to it are undone afterwards."""
    repo, base = pristine_upstream
    yield repo
    subprocess.run(["git", "reset", "-q", "--hard", base], cwd=repo, check=True)
    subprocess.run(["git", "clean", "-q", "-fdx"], cwd=repo, check=True)


def run_prepare(upstream: Path, datasets: Path, commit_id: str | None = None) -> str:
    commit_id = commit_id or commit(upstream).strip()
    return prepare(NAME, datasets, ["harbor"], gen_js_url=str(upstream), gen_js_commit=commit_id)


def tree_bytes(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_fresh(upstream: Path, tmp_path: Path) -> None:
    """PREP-5, PREP-7, PREP-15, SGJ-1..4, SGJ-9: the pinned commit is fetched; 766 TS/JS tasks kept, one task per
    drop rule filtered out, the skip list ignored; split by language 229 dev / 537 eval; LF only."""
    datasets = tmp_path / "datasets"
    summary = run_prepare(upstream, datasets)
    assert summary.startswith("prepared swe-gen-js: 766 tasks (229 dev, 537 eval)")
    dataset = datasets / NAME
    assert read_index(dataset) == KEPT_IDS
    rows = [json.loads(line) for line in (dataset / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    strata = {row["id"]: row["stratum"] for row in rows}
    assert {strata[i] for i in TS_IDS} == {"typescript"} and {strata[i] for i in JS_IDS} == {"javascript"}
    split = read_split(dataset)
    assert split.dev_fraction == 0.3
    assert len([i for i in split.dev if i in TS_IDS]) == 122 and len([i for i in split.dev if i in JS_IDS]) == 107
    assert [path for path, data in tree_bytes(dataset).items() if b"\r\n" in data] == []
    assert [p.name for p in datasets.iterdir()] == [NAME]  # no staging dir left behind


def test_transform(upstream: Path, tmp_path: Path) -> None:
    """SGJ-5, SGJ-6, SGJ-8: healthcheck makes the git baseline in the workdir, collect diffs against it; separate
    verifier; agent without network and with a 5400 s timeout, the verifier keeps upstream's; upstream test.sh kept
    unchanged behind the wrapper; everything else as upstream."""
    datasets = tmp_path / "datasets"
    run_prepare(upstream, datasets)
    task_id = TS_IDS[0]
    task = datasets / NAME / "tasks" / task_id
    doc = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))
    healthcheck = doc["environment"]["healthcheck"]
    assert healthcheck["command"].startswith("test -f package.json && test ! -e .git && ")
    assert "config user.name agent && " in healthcheck["command"]
    assert "config user.email agent@localhost && " in healthcheck["command"]
    assert healthcheck["command"].endswith("commit -q -m base && git -c safe.directory='*' update-ref refs/base HEAD")
    assert healthcheck["timeout_sec"] == 300.0
    [collect] = doc["verifier"]["collect"]
    assert collect["command"].endswith(
        "add -A && git -c safe.directory='*' diff --cached --binary refs/base > /logs/artifacts/model.patch"
    )
    assert collect["timeout_sec"] == 300.0
    assert doc["verifier"]["environment_mode"] == "separate"
    assert doc["agent"]["network_mode"] == "no-network"
    assert doc["agent"]["timeout_sec"] == 5400.0

    upstream_doc = tomllib.loads(UPSTREAM_TOML.format(language="typescript"))
    del doc["environment"]["healthcheck"], doc["verifier"]["collect"]
    del doc["verifier"]["environment_mode"], doc["agent"]["network_mode"]
    doc["agent"]["timeout_sec"] = 600.0
    assert doc == upstream_doc

    upstream_task = upstream / adapter.TASKS_SUBDIR / task_id
    assert (task / "tests" / "upstream_test.sh").read_text(encoding="utf-8") == UPSTREAM_TEST_SH
    assert (task / "tests" / "test.sh").read_bytes() == adapter.TEST_WRAPPER.read_bytes()
    for name in ("instruction.md", "environment/Dockerfile", "environment/bug.patch", "solution/fix.patch"):
        assert (task / name).read_bytes() == (upstream_task / name).read_bytes()


@pytest.mark.parametrize(
    "change",
    [
        lambda toml: toml.replace(
            "timeout_sec = 600.0\n\n[agent]", 'timeout_sec = 600.0\nenvironment_mode = "shared"\n\n[agent]'
        ),
        lambda toml: toml.replace('version = "1.0"', 'schema_version = "1.4"'),
        lambda toml: toml.replace("allow_internet = true", "allow_internet = false"),
        lambda toml: toml.replace("[verifier.env]", '[environment.healthcheck]\ncommand = "true"\n\n[verifier.env]'),
    ],
)
def test_shape_change(upstream: Path, tmp_path: Path, change: Callable[[str], str]) -> None:
    """PREP-6, PREP-10, SGJ-7: a kept task of unexpected shape fails prepare, naming it; no dataset written."""
    odd = JS_IDS[0]  # sorts first among kept tasks, so prepare fails before copying the rest
    write_task(upstream / adapter.TASKS_SUBDIR, odd, "javascript", change(UPSTREAM_TOML))
    datasets = tmp_path / "datasets"
    with pytest.raises(EvalHarnessError, match=f"task {odd} has an unexpected shape"):
        run_prepare(upstream, datasets)
    assert list(datasets.iterdir()) == []


def test_no_tags(upstream: Path, tmp_path: Path) -> None:
    """PREP-6, SGJ-4: a task without [metadata] tags fails prepare, naming it."""
    toml = UPSTREAM_TOML.replace('tags = [ "{language}", "library", "x",]\n', "")
    write_task(upstream / adapter.TASKS_SUBDIR, "biomejs__biome-1", "rust", toml)
    with pytest.raises(EvalHarnessError, match="task biomejs__biome-1 has no \\[metadata\\] tags"):
        run_prepare(upstream, tmp_path / "datasets")


def test_wrong_count(upstream: Path, tmp_path: Path) -> None:
    """PREP-5, SGJ-3: the filter keeps a different number -> fails reporting expected and actual."""
    write_task(upstream / adapter.TASKS_SUBDIR, "org__ts-extra-0", "typescript")
    with pytest.raises(EvalHarnessError, match="expected 766 tasks, the adapter kept 767"):
        run_prepare(upstream, tmp_path / "datasets")


def test_fetch_fails(upstream: Path, tmp_path: Path) -> None:
    """SGJ-1, PREP-10: the pinned commit is unreachable -> prepare fails naming the source; no dataset written."""
    commit(upstream)
    datasets = tmp_path / "datasets"
    with pytest.raises(EvalHarnessError, match="swe-gen-js: git fetch .* failed for "):
        run_prepare(upstream, datasets, commit_id="f" * 40)
    assert list(datasets.iterdir()) == []
