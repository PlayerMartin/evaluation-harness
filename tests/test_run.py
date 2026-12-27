import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from evalharness import EvalHarnessError
from evalharness.extension import Extension
from evalharness.pi_image import PI_IMAGE
from evalharness.regrade import AGENT_RUN_FIELDS, regrade
from evalharness.run import run
from evalharness.run_setup import Setup

FAKE_HARBOR = Path(__file__).with_name("fake_harbor.py")
FAKE_DOCKER = Path(__file__).with_name("fake_docker.py")
TASKS = {"dev": ["t-a", "t-b"], "eval": ["t-c"]}
KEY = "secret-key-value-123"
SETUP = {
    "name": "smoke",
    "dataset": "bench",
    "split": "dev",
    "repetitions": 2,
    "concurrency": 2,
    "endpoint": {"base_url": "https://llm.example/v1", "api": "openai-completions", "api_key_env": "E_KEY"},
    "model": {"id": "glm-5.3-flash", "context_window": 1000000, "max_tokens": 64000, "thinking": "high"},
}
TRIALS = ["t-a__r1", "t-a__r2", "t-b__r1", "t-b__r2"]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A project folder: prepared dataset, built Pi image, a setup file, and fake `harbor` and `docker` on PATH,
    for the tests that run the CLI itself."""
    dataset = tmp_path / "datasets" / "bench"
    all_tasks = sorted(TASKS["dev"] + TASKS["eval"])
    for task in all_tasks:
        (dataset / "tasks" / task).mkdir(parents=True)
    index = "".join(json.dumps({"id": t, "stratum": "s"}) + "\n" for t in all_tasks)
    (dataset / "index.jsonl").write_text(index, encoding="utf-8")
    split = {"dev_fraction": 0.3, "seed": 0, "dev": TASKS["dev"], "eval": TASKS["eval"]}
    (dataset / "split.json").write_text(json.dumps(split), encoding="utf-8")
    (tmp_path / "docker").mkdir()
    (tmp_path / "docker" / "images.json").write_text(json.dumps([PI_IMAGE]), encoding="utf-8")
    harbor = tmp_path / "bin" / "harbor"
    harbor.parent.mkdir()
    harbor.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_HARBOR}" "$@"\n', encoding="utf-8")
    harbor.chmod(0o755)
    docker = tmp_path / "bin" / "docker"
    state = tmp_path / "docker"
    docker.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_DOCKER}" "{state}" "$@"\n', encoding="utf-8")
    docker.chmod(0o755)
    write_setup(tmp_path, SETUP)
    scenarios(tmp_path, {})
    return tmp_path


def write_setup(project: Path, data: dict[str, object]) -> Path:
    path = project / "setup.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def scenarios(project: Path, by_trial: dict[str, object]) -> None:
    (project / "scenarios.json").write_text(json.dumps(by_trial), encoding="utf-8")


def environ(project: Path) -> dict[str, str]:
    return {
        "E_KEY": KEY,
        "FAKE_HARBOR_SCENARIOS": str(project / "scenarios.json"),
        "PATH": f"{project / 'bin'}{os.pathsep}{os.environ['PATH']}",
    }


def start(
    project: Path, target: Path, env: dict[str, str] | None = None, extensions: tuple[Extension, ...] = ()
) -> None:
    run(
        target,
        project / "runs",
        project / "datasets",
        extensions,
        project / ".env",
        [sys.executable, str(FAKE_HARBOR)],
        [sys.executable, str(FAKE_DOCKER), str(project / "docker")],
        env if env is not None else environ(project),
    )


def the_run_dir(project: Path) -> Path:
    (run_dir,) = [p for p in (project / "runs").iterdir() if p.is_dir()]
    return run_dir


def the_attempt(trial_dir: Path, number: int) -> Path:
    (attempt,) = trial_dir.glob(f"attempt-{number}-*")
    return attempt


def entry_names(trial_dir: Path) -> list[str]:
    return sorted(re.sub(r"-[0-9a-f]{8}$", "-<token>", p.name) for p in trial_dir.iterdir())


def lines(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_complete(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AGENT-2, EXEC-1, EXEC-4, EXEC-17, RES-1, RES-6, RES-8, RES-10: every trial once, with the Pi image mounted,
    records in order, attempt dir names unique across trials, summary and log line."""
    start(project, project / "setup.yaml")
    run_dir = the_run_dir(project)
    assert run_dir.name.startswith("smoke-")
    assert (run_dir / "setup.yaml").read_text(encoding="utf-8") == (project / "setup.yaml").read_text(encoding="utf-8")
    assert (run_dir / "pi-agent" / "models.json").is_file()
    attempt = the_attempt(run_dir / "trials" / "t-a__r1", 1)
    assert (attempt / "pi-session.jsonl").is_file() and (attempt / "harbor.log").is_file()
    config = yaml.safe_load((attempt / "harbor-config.yaml").read_text(encoding="utf-8"))
    assert config["environment"]["mounts"] == [  # AGENT-2
        {"type": "image", "source": PI_IMAGE, "target": "/opt/pi", "read_only": True}
    ]
    assert len({p.name for p in run_dir.glob("trials/*/attempt-*")}) == len(TRIALS)
    assert [r["trial_id"] for r in lines(run_dir / "results.jsonl")] == TRIALS
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary == {
        "trials": 4,
        "passed": 4,
        "failed": 0,
        "error": 0,
        "input_tokens": 4 * 300,
        "cache_read_tokens": 4 * 100,
        "output_tokens": 4 * 50,
        "turns": 8,
    }
    (entry,) = lines(project / "runs" / "log.jsonl")
    assert {k: entry[k] for k in ("run", "invocation", "interrupted", "no_outcome", "rerun", "warnings")} == {
        "run": run_dir.name,
        "invocation": "new",
        "interrupted": False,
        "no_outcome": 0,
        "rerun": [],
        "warnings": [],
    }
    printed = capsys.readouterr().out.splitlines()
    assert sorted(line for line in printed if line.startswith("t-")) == [f"{t} passed" for t in TRIALS]
    assert printed[-1].startswith("finished ") and "4 passed, 0 failed, 0 error, 0 without outcome of 4" in printed[-1]


def test_errors_listed(project: Path) -> None:
    """EXEC-6, EXEC-9, EXEC-20, RES-10: error trials count as neither; every error in rerun; warnings logged."""
    scenarios(
        project,
        {
            "t-a__r1": {"result": False},
            "t-a__r2": {"replies": [["error", "503: down", 0]], "reward": 0.0},
            "t-b__r1": {"reward": 0.0},
            "t-b__r2": {"stderr": "Extension error (x.ts): boom\n"},
        },
    )
    start(project, project / "setup.yaml")
    run_dir = the_run_dir(project)
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    assert (summary["passed"], summary["failed"], summary["error"]) == (1, 1, 2)
    (entry,) = lines(project / "runs" / "log.jsonl")
    assert entry["rerun"] == [
        "t-a__r1 harbor: Harbor wrote no result.json (see harbor.log)",
        "t-a__r2 provider: 503: down",
    ]
    assert entry["warnings"] == ["t-b__r2 Pi: Extension error (x.ts): boom"]


def test_resume(project: Path) -> None:
    """EXEC-12, EXEC-17: resume runs exactly the trials without outcome; their new attempt follows the cancelled one."""
    cancelled = {"exception": "CancelledError", "reward": None}
    scenarios(
        project,
        {
            "t-a__r1": {"replies": [["error", "503: down", 0]], "reward": 0.0},
            "t-a__r2": [cancelled, {}],
            "t-b__r1": [cancelled, {"reward": 0.0}],
        },
    )
    start(project, project / "setup.yaml")
    run_dir = the_run_dir(project)
    assert [r["trial_id"] for r in lines(run_dir / "results.jsonl")] == ["t-a__r1", "t-b__r2"]

    start(project, run_dir)
    records = {r["trial_id"]: r for r in lines(run_dir / "results.jsonl")}
    assert list(records) == TRIALS
    assert records["t-a__r1"]["error"] == "provider: 503: down"  # not re-run
    assert entry_names(run_dir / "trials" / "t-a__r1") == ["attempt-1-<token>", "outcome.json"]
    assert entry_names(run_dir / "trials" / "t-a__r2") == ["attempt-1-<token>", "attempt-2-<token>", "outcome.json"]
    assert [e["invocation"] for e in lines(project / "runs" / "log.jsonl")] == ["new", "resume"]


def test_re_run(project: Path) -> None:
    """RES-4, RES-7: attempt 1 cancelled, attempt 2 passed -> reward 1.0, counts from attempt 2 only, attempt-1 kept."""
    scenarios(project, {"t-a__r1": [{"exception": "CancelledError", "replies": [["stop", "", 999]]}, {}]})
    start(project, project / "setup.yaml")
    run_dir = the_run_dir(project)
    start(project, run_dir)
    record = json.loads((run_dir / "trials" / "t-a__r1" / "outcome.json").read_text(encoding="utf-8"))
    assert (record["reward"], record["output_tokens"]) == (1.0, 50)
    assert (the_attempt(run_dir / "trials" / "t-a__r1", 1) / "pi-session.jsonl").is_file()


def test_edited_setup(project: Path) -> None:
    """EXEC-11: setup file edited after the run started -> resume uses the copy in the run dir."""
    start(project, project / "setup.yaml")
    run_dir = the_run_dir(project)
    write_setup(project, {**SETUP, "repetitions": 5})
    start(project, run_dir)
    assert json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))["trials"] == 4


def test_run_twice(project: Path) -> None:
    """SETUP-5, EXEC-10: the same setup run twice -> two run dirs."""
    start(project, project / "setup.yaml")
    time.sleep(1.1)
    start(project, project / "setup.yaml")
    assert len([p for p in (project / "runs").iterdir() if p.is_dir()]) == 2


def test_no_secret_on_disk(project: Path) -> None:
    """SETUP-7: the key reaches Harbor only through its environment; no file in the run dir holds it."""
    start(project, project / "setup.yaml")
    for path in the_run_dir(project).rglob("*"):
        if path.is_file():
            assert KEY not in path.read_text(encoding="utf-8", errors="replace"), path


def test_typo(project: Path) -> None:
    """SETUP-3, SETUP-10: key `repetitons` -> run fails before any trial, naming the key."""
    write_setup(project, {**SETUP, "repetitons": 3})
    with pytest.raises(EvalHarnessError, match="repetitons"):
        start(project, project / "setup.yaml")
    assert not (project / "runs").exists()


def test_missing_key(project: Path) -> None:
    """SETUP-7, SETUP-10: api_key_env set neither in env nor .env -> run fails before any trial, naming it."""
    env = environ(project)
    del env["E_KEY"]
    with pytest.raises(EvalHarnessError, match="E_KEY"):
        start(project, project / "setup.yaml", env)
    assert not (project / "runs").exists()


def test_drift(project: Path) -> None:
    """SPLIT-7: split lists a task missing from the index -> run fails before any trial, naming the task."""
    split = {"dev_fraction": 0.3, "seed": 0, "dev": ["t-a", "t-b", "t-x"], "eval": ["t-c"]}
    (project / "datasets" / "bench" / "split.json").write_text(json.dumps(split), encoding="utf-8")
    with pytest.raises(EvalHarnessError, match="t-x"):
        start(project, project / "setup.yaml")
    assert not (project / "runs").exists()


def test_task_dir_missing(project: Path) -> None:
    """EXEC-18: a selected task dir is missing -> run fails before any trial."""
    (project / "datasets" / "bench" / "tasks" / "t-b").rmdir()
    with pytest.raises(EvalHarnessError, match="t-b"):
        start(project, project / "setup.yaml")


def test_interrupt(project: Path) -> None:
    """EXEC-14, EXEC-15, EXEC-16, RES-6: Ctrl-C with 2 attempts running -> no new attempt, those 2 trials have no
    outcome, results cover the finished one."""
    if sys.platform == "win32":
        pytest.skip("Ctrl-C to a process group is POSIX-only; on Windows it is checked by a manual smoke run")
    wait = {"wait_for_ctrl_c": True}
    scenarios(project, {"t-a__r2": wait, "t-b__r1": wait, "t-b__r2": wait})
    env = {**os.environ, **environ(project)}
    command = [sys.executable, "-m", "evalharness.cli", "run", "setup.yaml"]
    process = subprocess.Popen(command, cwd=project, env=env, start_new_session=True, stdout=subprocess.PIPE, text=True)
    deadline = time.time() + 30
    while time.time() < deadline:
        started = list((project / "runs").glob("*/trials/*/attempt-1-*/agent"))
        if len(started) == 3:  # t-a__r1 finished, t-a__r2 and t-b__r1 waiting
            break
        time.sleep(0.05)
    os.killpg(process.pid, signal.SIGINT)  # what the terminal does on Ctrl-C
    stdout, _ = process.communicate(timeout=30)
    assert process.returncode == 0
    run_dir = the_run_dir(project)
    assert [r["trial_id"] for r in lines(run_dir / "results.jsonl")] == ["t-a__r1"]
    assert not (run_dir / "trials" / "t-b__r2").exists()
    assert not (run_dir / "trials" / "t-a__r2" / "outcome.json").exists()
    (entry,) = lines(project / "runs" / "log.jsonl")
    assert (entry["interrupted"], entry["no_outcome"]) == (True, 3)
    assert stdout.splitlines()[-1].startswith("interrupted ")


def regrade_run(project: Path, run_dir: Path, concurrency: int | None = None) -> None:
    regrade(
        run_dir,
        project / "runs",
        project / "datasets",
        [sys.executable, str(FAKE_HARBOR)],
        concurrency,
        environ(project),
    )


def select(run_dir: Path, trial_id: str) -> None:
    """EXEC-21: a trial is selected for a regrade by renaming its outcome.json."""
    trial_dir = run_dir / "trials" / trial_id
    (trial_dir / "outcome.json").rename(trial_dir / "outcome.old.json")


def test_regrade_selection(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """EXEC-21, EXEC-22, EXEC-23, EXEC-24, RES-10: only trials without outcome.json whose last attempt has a
    gradable result are regraded, into a new attempt with the current task dir; the others keep no outcome."""
    environment_error = {"exception": "RuntimeError", "agent_started": False, "reward": None}
    scenarios(project, {"t-a__r2": [{"reward": 0.0}, {"reward": 1.0}], "t-b__r1": environment_error})
    start(project, project / "setup.yaml")
    run_dir = the_run_dir(project)
    select(run_dir, "t-a__r2")
    select(run_dir, "t-b__r1")
    capsys.readouterr()

    regrade_run(project, run_dir)
    assert entry_names(run_dir / "trials" / "t-a__r1") == ["attempt-1-<token>", "outcome.json"]
    trial_dir = run_dir / "trials" / "t-a__r2"
    assert entry_names(trial_dir) == ["attempt-1-<token>", "attempt-2-<token>", "outcome.json", "outcome.old.json"]
    assert json.loads((trial_dir / "outcome.json").read_text(encoding="utf-8"))["reward"] == 1.0
    assert "with t-a" in (the_attempt(trial_dir, 2) / "harbor.log").read_text(encoding="utf-8")
    assert entry_names(run_dir / "trials" / "t-b__r1") == ["attempt-1-<token>", "outcome.old.json"]
    printed = capsys.readouterr().out.splitlines()
    assert "t-a__r2 passed" in printed and "t-b__r1 not regraded (environment)" in printed
    assert [r["trial_id"] for r in lines(run_dir / "results.jsonl")] == ["t-a__r1", "t-a__r2", "t-b__r2"]
    assert [e["invocation"] for e in lines(project / "runs" / "log.jsonl")] == ["new", "regrade"]


def test_regrade_keeps_agent_run(project: Path) -> None:
    """EXEC-24, EXEC-26, RES-4: the regrade attempt has the source's Pi session and agent run times; the record
    keeps its tokens and turns and gets the new grading."""
    start(project, project / "setup.yaml")
    run_dir = the_run_dir(project)
    trial_dir = run_dir / "trials" / "t-a__r1"
    old = json.loads((trial_dir / "outcome.json").read_text(encoding="utf-8"))
    select(run_dir, "t-a__r1")

    regrade_run(project, run_dir)
    source, regraded = the_attempt(trial_dir, 1), the_attempt(trial_dir, 2)
    assert (regraded / "pi-session.jsonl").read_bytes() == (source / "pi-session.jsonl").read_bytes()
    source_result = json.loads((source / "result.json").read_text(encoding="utf-8"))
    result = json.loads((regraded / "result.json").read_text(encoding="utf-8"))
    assert {f: result[f] for f in AGENT_RUN_FIELDS} == {f: source_result[f] for f in AGENT_RUN_FIELDS}
    assert result["verifier"] == {"started_at": "2026-12-14T17:00:01"}  # the regrade's own grading
    assert json.loads((trial_dir / "outcome.json").read_text(encoding="utf-8")) == old


def test_regraded_agent_timeout(project: Path) -> None:
    """EXEC-6, EXEC-26: an agent timeout keeps its exception in the regrade but not agent_execution; with the
    source's copied, the new reward decides, not `environment`."""
    scenarios(project, {"t-a__r1": [{"exception": "AgentTimeoutError", "reward": 0.0}, {"reward": 1.0}]})
    start(project, project / "setup.yaml")
    run_dir = the_run_dir(project)
    trial_dir = run_dir / "trials" / "t-a__r1"
    assert json.loads((trial_dir / "outcome.json").read_text(encoding="utf-8"))["reward"] == 0.0
    select(run_dir, "t-a__r1")

    regrade_run(project, run_dir)
    record = json.loads((trial_dir / "outcome.json").read_text(encoding="utf-8"))
    assert (record["reward"], record["error"]) == (1.0, None)


def test_regrade_concurrency(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """EXEC-21: --concurrency replaces the setup's for this invocation; below 1 is refused."""
    write_setup(project, {**SETUP, "concurrency": 1})
    start(project, project / "setup.yaml")
    run_dir = the_run_dir(project)
    for trial_id in TRIALS:
        select(run_dir, trial_id)
    capsys.readouterr()

    regrade_run(project, run_dir, concurrency=4)
    assert capsys.readouterr().out.splitlines()[0].endswith("4 of 4 trials without outcome, 4 at a time")
    with pytest.raises(EvalHarnessError, match="--concurrency must be at least 1"):
        regrade_run(project, run_dir, concurrency=0)


def mounts(project: Path, trial: str) -> dict[str, str]:
    """Target -> source of every mount in the trial's Harbor config; all are read-only."""
    config_path = the_attempt(the_run_dir(project) / "trials" / trial, 1) / "harbor-config.yaml"
    found = yaml.safe_load(config_path.read_text(encoding="utf-8"))["environment"]["mounts"]
    assert all(m["read_only"] is True for m in found)
    return {m["target"]: m["source"] for m in found}


def extension_setup(project: Path) -> Path:
    """A setup that lists the extension `tools`."""
    folder = project / "ext" / "tools"
    (folder / "pi-extension").mkdir(parents=True)
    (folder / "pi-extension" / "index.ts").write_text("", encoding="utf-8")
    return write_setup(project, {**SETUP, "agent": {"extensions": [str(folder)]}})


def test_extension_hooks(project: Path) -> None:
    """AGENT-19 Hooks: check once with the split's tasks, each trial its task's mounts, every attempt handed over; a
    resumed run does the same."""
    checked, attempts = [], []
    tools = Extension(
        name="tools",
        check_run=lambda setup, task_ids, docker: checked.append((setup.dataset, task_ids)),
        mounts=lambda task: [{"type": "image", "source": f"image-{task}", "target": "/opt/tools", "read_only": True}],
        after_attempt=lambda attempt_dir: attempts.append(attempt_dir.parent.name),
    )
    start(project, extension_setup(project), extensions=(tools,))
    assert checked == [("bench", ["t-a", "t-b"])]
    assert mounts(project, "t-b__r1") == {"/opt/pi": PI_IMAGE, "/opt/tools": "image-t-b"}
    assert sorted(attempts) == TRIALS

    shutil.rmtree(the_run_dir(project) / "trials" / "t-a__r2")
    start(project, the_run_dir(project), extensions=(tools,))
    assert mounts(project, "t-a__r2")["/opt/tools"] == "image-t-a"
    assert len(checked) == 2 and attempts[-1] == "t-a__r2" and len(attempts) == 5


def test_extension_not_listed(project: Path) -> None:
    """AGENT-19: a setup that doesn't list the extension runs as if it didn't exist."""

    def fail(*_: object) -> None:
        raise AssertionError("hook of an extension that isn't listed")

    tools = Extension(name="tools", check_run=fail, mounts=fail, after_attempt=fail)  # pyright: ignore[reportArgumentType]
    start(project, project / "setup.yaml", extensions=(tools,))
    assert mounts(project, "t-a__r1") == {"/opt/pi": PI_IMAGE}


def test_extension_check_fails(project: Path) -> None:
    """AGENT-19: a failing check stops `run` before any trial."""

    def missing(setup: Setup, task_ids: list[str], docker: list[str]) -> None:
        raise EvalHarnessError("tools: nothing prepared")

    with pytest.raises(EvalHarnessError, match="nothing prepared"):
        start(project, extension_setup(project), extensions=(Extension(name="tools", check_run=missing),))
    assert not (project / "runs").exists()
