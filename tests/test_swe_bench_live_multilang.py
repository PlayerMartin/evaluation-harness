import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from evalharness import EvalHarnessError
from evalharness.benchmarks.swe_bench_live_multilang import adapter, grade
from evalharness.dataset import read_index, read_split
from evalharness.prepare import prepare

NAME = adapter.NAME
BASE = "0123456789abcdef0123456789abcdef01234567"
PARSER = (
    "def parser(log: str) -> dict[str, str]:\n    return dict(line.split(' ', 1)[::-1] for line in log.splitlines())\n"
)
# SBL-2: kept counts per split; the excluded rows all go into the JS file.
TS_IDS = [f"org__ts-repo-{i}" for i in range(98)]
JS_IDS = [f"org__js-repo-{i}" for i in range(91)]
EXCLUDED_IDS = sorted(
    adapter.NOT_JS_TS
    | adapter.MISSING_IMAGE
    | adapter.GOLD_FAILS
    | adapter.DURATION_IDS
    | adapter.FLAKY_GOLD
    | adapter.VERIFIER_TIMEOUT
)


def record(instance_id: str, **changes: object) -> dict[str, object]:
    row: dict[str, object] = {
        "repo": "org/repo",
        "instance_id": instance_id,
        "base_commit": BASE,
        "docker_image": f"starryzhang/sweb.eval.x86_64.{instance_id.lower()}",
        "problem_statement": f"Fix {instance_id} — résumé\n",
        "patch": "diff --git a/src/a.ts b/src/a.ts\n",
        "test_patch": "diff --git a/test/a.test.ts b/test/a.test.ts\n",
        "hints_text": "not used",
        "log_parser": PARSER,
        "rebuild_cmds": ["npm install", "npm run build"],
        "test_cmds": ["npx vitest run > out.log"],
        "print_cmds": ["cat out.log"],
        "FAIL_TO_PASS": ["suite fixes it"],
        "PASS_TO_PASS": ["suite still works"],
    }
    return row | changes


def write_parquet(hf: Path, split: str, rows: list[dict[str, object]]) -> None:
    path = hf / adapter.REVISION / "data" / f"{split}-00000-of-00001.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), path)


@pytest.fixture
def hf(tmp_path: Path) -> Path:
    """The pinned Hugging Face revision in miniature: the two parquet files under <base>/<revision>/data/."""
    hf = tmp_path / "hf"
    write_parquet(hf, "ts", [record(i) for i in TS_IDS])
    write_parquet(hf, "js", [record(i) for i in JS_IDS + EXCLUDED_IDS])
    return hf


def run_prepare(hf: Path, datasets: Path) -> str:
    return prepare(NAME, datasets, ["harbor"], live_base_url=hf.as_uri())


def tree_bytes(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_fresh(hf: Path, tmp_path: Path) -> None:
    """PREP-5, PREP-7, PREP-15, SBL-1..5, SBL-9: both pinned files read; 189 tasks kept, the 30 excluded rows absent;
    a fresh split by split name; one task dir per row with the files of SBL-5; LF only."""
    datasets = tmp_path / "datasets"
    summary = run_prepare(hf, datasets)
    assert summary.startswith("prepared swe-bench-live-multilang: 189 tasks (56 dev, 133 eval)")
    dataset = datasets / NAME
    assert read_index(dataset) == sorted(TS_IDS + JS_IDS)
    rows = [json.loads(line) for line in (dataset / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {row["id"]: row["stratum"] for row in rows} == {t: "ts" for t in TS_IDS} | {t: "js" for t in JS_IDS}
    split = read_split(dataset)
    assert split.dev_fraction == 0.3 and (len(split.dev), len(split.eval)) == (56, 133)
    assert sum(t in TS_IDS for t in split.dev) == 29
    task = dataset / "tasks" / TS_IDS[0]
    assert sorted(tree_bytes(task)) == [
        "environment/Dockerfile",
        "instruction.md",
        "solution/solution.patch",
        "solution/solve.sh",
        "task.toml",
        "tests/apply.sh",
        "tests/config.json",
        "tests/grade.py",
        "tests/parser.py",
        "tests/run_tests.sh",
        "tests/test.patch",
        "tests/test.sh",
    ]
    assert (task / "instruction.md").read_text(encoding="utf-8") == f"Fix {TS_IDS[0]} — résumé\n"
    assert (
        (task / "environment" / "Dockerfile")
        .read_text(encoding="utf-8")
        .startswith(f"FROM starryzhang/sweb.eval.x86_64.{TS_IDS[0]}\nRUN ")
    )
    assert (task / "tests" / "parser.py").read_text(encoding="utf-8") == PARSER
    assert json.loads((task / "tests" / "config.json").read_text(encoding="utf-8")) == {
        "instance_id": TS_IDS[0],
        "log": "/logs/verifier/post_patch_log.txt",
        "FAIL_TO_PASS": ["suite fixes it"],
        "PASS_TO_PASS": ["suite still works"],
    }
    assert [path for path, data in tree_bytes(dataset).items() if b"\r\n" in data] == []
    assert [p.name for p in datasets.iterdir()] == [NAME]  # no staging dir left behind


def test_history_stripped(hf: Path, tmp_path: Path) -> None:
    """SBL-5, SBL-10: the Dockerfile strips remotes, refs, reflogs and unreachable objects, then checks against the
    row's base commit."""
    datasets = tmp_path / "datasets"
    run_prepare(hf, datasets)
    lines = (datasets / NAME / "tasks" / TS_IDS[0] / "environment" / "Dockerfile").read_text(encoding="utf-8")
    image, run = lines.splitlines()
    assert image == f"FROM starryzhang/sweb.eval.x86_64.{TS_IDS[0]}"
    assert run.startswith("RUN cd /testbed && ")
    for step in ("remote remove", "update-ref -d", "rm -f .git/FETCH_HEAD", "reflog expire --expire=now --all"):
        assert step in run
    assert run.endswith(
        f"gc --prune=now --quiet && test \"$(git -c safe.directory='*' rev-list --all --not {BASE} --count)\" = 0"
    )
    doc = tomllib.loads((datasets / NAME / "tasks" / TS_IDS[0] / "task.toml").read_text(encoding="utf-8"))
    assert "docker_image" not in doc["environment"]


def test_task_toml(hf: Path, tmp_path: Path) -> None:
    """SBL-6, SBL-7, SBL-8: collect against the start in /testbed, separate public verifier, agent without network,
    upstream's resources, DeepSWE's timeouts."""
    datasets = tmp_path / "datasets"
    run_prepare(hf, datasets)
    doc = tomllib.loads((datasets / NAME / "tasks" / JS_IDS[0] / "task.toml").read_text(encoding="utf-8"))
    assert doc["task"]["name"] == f"swe-bench-live/{JS_IDS[0]}"
    healthcheck = doc["environment"]["healthcheck"]["command"]
    assert healthcheck.startswith("cd /testbed && ")
    assert "config user.name agent && " in healthcheck and "config user.email agent@localhost && " in healthcheck
    assert "ls-files --others --exclude-standard | sed 's|^|/|' >> .git/info/exclude && " in healthcheck
    assert healthcheck.endswith("stash create) && git -c safe.directory='*' update-ref refs/start \"${start:-HEAD}\"")
    assert doc["environment"]["healthcheck"]["timeout_sec"] == 300.0
    [collect] = doc["verifier"]["collect"]
    assert collect["command"].startswith("cd /testbed && ")
    assert collect["command"].endswith(
        "diff --cached --binary refs/start > /logs/artifacts/model.patch.tmp && "
        "mv /logs/artifacts/model.patch.tmp /logs/artifacts/model.patch"
    )
    assert collect["timeout_sec"] == 300.0
    verifier = {k: v for k, v in doc["verifier"].items() if k != "collect"}
    assert verifier == {"network_mode": "public", "environment_mode": "separate", "timeout_sec": 3000.0}
    assert doc["agent"] == {"network_mode": "no-network", "timeout_sec": 5400.0}
    environment = doc["environment"]
    assert (environment["network_mode"], environment["cpus"], environment["memory_mb"]) == ("public", 4, 16384)


def test_run_tests_sh(hf: Path, tmp_path: Path) -> None:
    """SBL-7: rebuild, then test commands, each list joined with ' ; '; only the print commands' output is the log."""
    datasets = tmp_path / "datasets"
    run_prepare(hf, datasets)
    text = (datasets / NAME / "tasks" / TS_IDS[0] / "tests" / "run_tests.sh").read_text(encoding="utf-8")
    assert text == (
        "npm install ; npm run build\n"
        "npx vitest run > out.log\n"
        "{ cat out.log ; } > /logs/verifier/post_patch_log.txt 2>&1\n"
    )


def test_patches_byte_exact(hf: Path, tmp_path: Path) -> None:
    """PREP-15, SBL-5: CRLF lines inside upstream's patches are written unchanged."""
    patch = "diff --git a/w.bat b/w.bat\n-old\r\n+new\r\n"
    write_parquet(hf, "ts", [record(i, patch=patch) for i in TS_IDS])
    datasets = tmp_path / "datasets"
    run_prepare(hf, datasets)
    assert (datasets / NAME / "tasks" / TS_IDS[5] / "solution" / "solution.patch").read_bytes() == patch.encode()


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"base_commit": "68dafce"}, "base_commit is not 40 lowercase hex digits"),
        ({"FAIL_TO_PASS": []}, "FAIL_TO_PASS is empty"),
        ({"log_parser": "pytest"}, "log_parser defines no parser function"),
        ({"print_cmds": []}, "print_cmds is empty"),
        ({"PASS_TO_PASS": None}, "PASS_TO_PASS is not a list of strings"),
    ],
)
def test_bad_row(hf: Path, tmp_path: Path, changes: dict[str, object], message: str) -> None:
    """PREP-6, PREP-10, SBL-4: a row of unexpected shape fails prepare, naming the row; no dataset written. Excluded
    rows are checked too."""
    odd = EXCLUDED_IDS[0]
    write_parquet(hf, "js", [record(i) for i in JS_IDS] + [record(i, **changes) for i in EXCLUDED_IDS])
    datasets = tmp_path / "datasets"
    with pytest.raises(EvalHarnessError, match=f"js row {len(JS_IDS)} \\({odd}\\): {message}"):
        run_prepare(hf, datasets)
    assert list(datasets.iterdir()) == []


def test_duplicate_id(hf: Path, tmp_path: Path) -> None:
    """PREP-6, SBL-4: an instance_id in both files fails prepare."""
    write_parquet(hf, "js", [record(i) for i in JS_IDS + EXCLUDED_IDS + [TS_IDS[0]]])
    with pytest.raises(EvalHarnessError, match=f"instance_id {TS_IDS[0]} occurs twice"):
        run_prepare(hf, tmp_path / "datasets")


def test_wrong_count(hf: Path, tmp_path: Path) -> None:
    """PREP-5, SBL-3: the filter keeps a different number -> fails reporting expected and actual."""
    write_parquet(hf, "ts", [record(i) for i in TS_IDS + ["org__extra-1"]])
    with pytest.raises(EvalHarnessError, match="expected 189 tasks, the adapter kept 190"):
        run_prepare(hf, tmp_path / "datasets")


def test_download_fails(tmp_path: Path) -> None:
    """SBL-1, PREP-10: a pinned file can't be downloaded -> prepare fails naming its URL; no dataset written."""
    datasets = tmp_path / "datasets"
    with pytest.raises(EvalHarnessError, match=f"downloading .*/{adapter.REVISION}/data/ts-00000-of-00001.parquet"):
        run_prepare(tmp_path / "missing", datasets)
    assert list(datasets.iterdir()) == []


def git_bash() -> str | None:
    # On Windows, System32's bash.exe is WSL's; Git for Windows ships its own bash next to git.
    found = shutil.which("bash")
    if found and "system32" not in found.lower():
        return found
    git_exe = shutil.which("git")
    if git_exe is None:
        return None
    candidate = Path(git_exe).parents[1] / "usr" / "bin" / "bash.exe"
    return str(candidate) if candidate.exists() else None


# Windows' default core.autocrlf=true would turn this test's LF files into CRLF.
GIT_ENV = {**os.environ, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.autocrlf", "GIT_CONFIG_VALUE_0": "false"}


def git(repo: Path, *args: str) -> str:
    command = ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args]
    return subprocess.run(command, cwd=repo, env=GIT_ENV, check=True, capture_output=True, text=True).stdout


def write_files(root: Path, files: dict[str, str | None]) -> None:
    """None deletes the file."""
    for name, text in files.items():
        if text is None:
            (root / name).unlink(missing_ok=True)
            continue
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8", newline="\n")


def patch_between(repo: Path, before: dict[str, str | None], after: dict[str, str | None]) -> str:
    repo.mkdir()
    git(repo, "init", "-q")
    write_files(repo, before)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "before")
    write_files(repo, after)
    git(repo, "add", "-A")
    return git(repo, "diff", "--cached", "--binary")


@pytest.mark.skipif(git_bash() is None, reason="needs bash (Git Bash on Windows)")
def test_test_files_reset(tmp_path: Path) -> None:
    """SBL-7: apply.sh keeps the agent's source edit; every file the test patch touches is as shipped plus the test
    patch: the agent's edits dropped, the image's own change kept, the file the patch creates its own, the file it
    renames (to a name git quotes) renamed from the shipped version."""
    old_test = "".join(f"o{i}\n" for i in range(8))
    committed: dict[str, str | None] = {"src/a.ts": "one\n", "test/a.test.ts": "t1\nt2\n", "test/old.test.ts": old_test}
    shipped = committed | {"test/a.test.ts": "t1\nt2\nshipped\n"}
    agent = shipped | {
        "src/a.ts": "two\n",
        "test/a.test.ts": "agent\nt1\nt2\nshipped\n",
        "test/new.test.ts": "mine\n",
        "test/old.test.ts": "agent\n" + old_test,
    }
    hidden = shipped | {
        "test/a.test.ts": "t1\nt2\nshipped\nhidden\n",
        "test/new.test.ts": "hidden\n",
        "test/old.test.ts": None,
        "test/\u00fc.test.ts": old_test + "renamed\n",
    }
    agent_patch = tmp_path / "model.patch"
    agent_patch.write_text(patch_between(tmp_path / "agent", shipped, agent), encoding="utf-8", newline="\n")
    test_patch = tmp_path / "test.patch"
    test_patch.write_text(patch_between(tmp_path / "hidden", shipped, hidden), encoding="utf-8", newline="\n")
    assert 'rename to "test/\\303\\274.test.ts"' in test_patch.read_text(encoding="utf-8")
    repo = tmp_path / "testbed"
    repo.mkdir()
    git(repo, "init", "-q")
    write_files(repo, committed)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    write_files(repo, shipped)  # the image ships a test file changed against its commit

    script = (Path(adapter.__file__).parent / "apply.sh").as_posix()
    args = [str(git_bash()), script, agent_patch.as_posix(), test_patch.as_posix()]
    subprocess.run(args, cwd=repo, env=GIT_ENV, check=True, capture_output=True)

    names = ("src/a.ts", "test/a.test.ts", "test/new.test.ts", "test/\u00fc.test.ts")
    assert {name: (repo / name).read_text(encoding="utf-8") for name in names} == {
        "src/a.ts": "two\n",
        "test/a.test.ts": "t1\nt2\nshipped\nhidden\n",
        "test/new.test.ts": "hidden\n",
        "test/\u00fc.test.ts": old_test + "renamed\n",
    }
    assert not (repo / "test/old.test.ts").exists()


def test_resolved() -> None:
    """SBL-7: every F2P and every P2P test passes -> resolved."""
    statuses = {"f1": "pass", "f2": "PASSED", "p1": "pass"}
    assert grade.is_resolved(statuses, ["f1", "f2"], ["p1"])


def test_p2p_missing() -> None:
    """SBL-7: a P2P test without a result -> not resolved."""
    assert not grade.is_resolved({"f1": "pass", "p1": "pass"}, ["f1"], ["p1", "p2"])


def test_f2p_fails() -> None:
    """SBL-7: an F2P test that fails -> not resolved; a skipped one neither passes nor fails."""
    assert not grade.is_resolved({"f1": "pass", "f2": "fail", "p1": "pass"}, ["f1", "f2"], ["p1"])
    assert not grade.is_resolved({"f1": "skip", "p1": "pass"}, ["f1"], ["p1"])


def test_truncated_id() -> None:
    """SBL-7: an expected id with an open bracket matches the parser key whose first word it is."""
    assert grade.resolve_test_case("test_a[x", {"test_a[x y]": "pass"}) == "test_a[x y]"
    assert grade.resolve_test_case("test_a[x", {"test_a[x y]": "pass", "test_a[x z]": "fail"}) is None
    assert grade.is_resolved({"test_a[x y]": "pass", "p1": "pass"}, ["test_a[x"], ["p1"])


def write_verifier_inputs(tests: Path, verifier: Path, parser: str, log: bytes) -> None:
    tests.mkdir()
    verifier.mkdir()
    log_path = verifier / "post_patch_log.txt"
    config = {"instance_id": "org__repo-1", "log": str(log_path), "FAIL_TO_PASS": ["f1"], "PASS_TO_PASS": ["p1"]}
    (tests / "config.json").write_text(json.dumps(config), encoding="utf-8", newline="\n")
    (tests / "parser.py").write_text(parser, encoding="utf-8", newline="\n")
    log_path.write_bytes(log)


def test_grade_writes_reward(tmp_path: Path) -> None:
    """SBL-7: grade.py parses the log, keeps the statuses and writes reward 1 when resolved."""
    tests, verifier = tmp_path / "tests", tmp_path / "verifier"
    write_verifier_inputs(tests, verifier, PARSER, b"pass f1\npass p1\n")
    assert grade.main(tests, verifier) == 0
    assert (verifier / "reward.txt").read_text(encoding="utf-8") == "1\n"
    assert json.loads((verifier / "status.json").read_text(encoding="utf-8")) == {"f1": "pass", "p1": "pass"}


def test_parser_raises(tmp_path: Path) -> None:
    """SBL-7: a parser that raises -> reward 0, as upstream counts the instance error unresolved."""
    tests, verifier = tmp_path / "tests", tmp_path / "verifier"
    write_verifier_inputs(tests, verifier, "def parser(log):\n    raise ValueError('no JSON')\n", b"")
    assert grade.main(tests, verifier) == 0
    assert (verifier / "reward.txt").read_text(encoding="utf-8") == "0\n"


def test_log_cleaned(tmp_path: Path) -> None:
    """SBL-7: the parser gets the log as upstream's terminal reader gave it: ANSI escapes, \\r and invalid UTF-8
    removed."""
    tests, verifier = tmp_path / "tests", tmp_path / "verifier"
    keep_log = "def parser(log):\n    return {'seen': log}\n"
    write_verifier_inputs(tests, verifier, keep_log, b"\x1b[32m\xe2\x9c\x93 pass\x1b[0m f1\r\n\xffok\r\n")
    grade.main(tests, verifier)
    assert json.loads((verifier / "status.json").read_text(encoding="utf-8")) == {"seen": "\u2713 pass f1\nok\n"}
