"""scripts/scheduler/: real processes, locks and Ctrl-C, with a fake EvalHarness and endpoint."""

import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("the scheduler is for Windows", allow_module_level=True)

import _winapi

import scheduler
import step
from endpoint import EXPECTED, deployments, differences
from fake_evalharness import write_trial
from state import Ended, Item, State, add, is_locked, load, move, now_text, requeue, settle, take, update

SCRIPTS = Path(scheduler.__file__).parent
TESTS = Path(__file__).parent
FAKE = [sys.executable, str(TESTS / "fake_evalharness.py")]
NONE_RUNNING = [sys.executable, "-c", "print('INFO: No tasks')"]
ONE_RUNNING = [sys.executable, "-c", "print('evalharness.exe  1')"]
DS, GLM = "deepseek-v4.1-flash", "glm-5.3-flash"


def answer(**ds_fields: object) -> bytes:
    models = [
        {"model_name": name, "model_info": {**info, **(ds_fields if name == DS else {})}}
        for name, info in EXPECTED.items()
    ]
    return json.dumps({"data": models}).encode()


@pytest.fixture
def runs(tmp_path: Path) -> Path:
    (tmp_path / "pyproject.toml").touch()
    (tmp_path / "runs").mkdir()
    dataset = tmp_path / "datasets/bench"
    dataset.mkdir(parents=True)
    split = {"dev_fraction": 0.5, "seed": 0, "dev": ["a", "b"], "eval": ["c"]}
    (dataset / "split.json").write_text(json.dumps(split), encoding="utf-8")
    return (tmp_path / "runs").resolve()


def write_setup(folder: Path, name: str, extra: str = "", repetitions: int = 2) -> Path:
    path = folder / f"{name}.yaml"
    path.write_text(
        f"name: {name}\ndataset: bench\nsplit: dev\nrepetitions: {repetitions}\nconcurrency: 2\n"
        "endpoint: {base_url: https://x, api: y, api_key_env: Z}\n"
        f"model: {{id: {DS}, context_window: 1, max_tokens: 1, thinking: max}}\n{extra}",
        encoding="utf-8",
    )
    return path


def fake_docker(runs: Path) -> list[str]:
    return [sys.executable, str(TESTS / "fake_docker_ps.py"), str(runs / "containers.txt")]


def stop(runs: Path) -> None:
    scheduler.stop(runs, lambda _: answer(), fake_docker(runs))


def kill(runs: Path) -> None:
    scheduler.kill(runs, lambda _: answer(), fake_docker(runs))


def add_run(runs: Path, setup: Path) -> None:
    item = scheduler.run_item(runs, setup, [sys.executable])
    update(runs, lambda state: add(state, item))


def add_command(runs: Path, name: str, code: str, hours: float | None = None) -> None:
    item = scheduler.command_item(name, hours, [sys.executable, "-c", code], runs.parent)
    update(runs, lambda state: add(state, item))


def one_step(runs: Path, tasklist: list[str] = NONE_RUNNING, reply: Callable[[], bytes] = answer) -> State:
    step.step(runs, FAKE, tasklist, lambda _: reply(), fake_docker(runs), between_checks=0)
    return load(runs)


def steps_until(runs: Path, reached: Callable[[State], bool]) -> State:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        state = one_step(runs)
        if reached(state):
            return state
        time.sleep(0.05)
    raise AssertionError(f"not reached: {load(runs)}")


def names(state: State) -> list[str]:
    return [item.name for item in state.queued]


def log(runs: Path, item: Item) -> str:
    return step.log_file(runs, item).read_text(encoding="utf-8")


def test_two_kinds_run_one_after_the_other(runs: Path) -> None:
    """SCHED-3, 4, 7, 10, 14, 21"""
    add_run(runs, write_setup(runs.parent, "fast"))
    add_command(runs, "grade", "print('graded')")
    state = steps_until(runs, lambda s: s.running is not None and s.running.name == "grade")
    run = state.finished[0]
    assert run.exit_code == 0 and run.run_dir is not None
    assert len(list((runs / run.run_dir).glob("trials/*/outcome.json"))) == 4
    assert [(runs / "queue/endpoint" / name).read_bytes() for name in run.endpoint_files] == [answer(), answer()]
    state = steps_until(runs, lambda s: len(s.finished) == 2)
    assert log(runs, state.finished[1]).strip() == "graded"


def test_worktree_item_runs_in_its_checkout(runs: Path) -> None:
    """SCHED-3, 8: a setup of another checkout runs there."""
    other = runs.parent / ".worktrees/x"
    shutil.copytree(runs.parent / "datasets", other / "datasets")
    (other / "pyproject.toml").touch()
    setup = write_setup(other, "fast")
    with pytest.raises(SystemExit, match="own runs"):
        scheduler.run_item(runs, setup, [sys.executable])
    _winapi.CreateJunction(str(runs), str(other / "runs"))
    item = scheduler.run_item(runs, setup, [sys.executable])
    assert (Path(item.folder), item.target) == (other, "fast.yaml")


def test_command_runs_where_it_was_added(runs: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    """SCHED-4: any folder, also outside every checkout."""
    folder = tmp_path_factory.mktemp("elsewhere")
    code = [sys.executable, "-c", "import os; print(os.getcwd())"]
    update(runs, lambda state: add(state, scheduler.command_item("where", None, code, folder)))
    state = steps_until(runs, lambda s: bool(s.finished))
    assert Path(log(runs, state.finished[0]).strip()) == folder


def test_another_checkout_uses_the_main_scheduler(tmp_path: Path) -> None:
    """SCHED-29: the version in a worktree never touches the queue; without one in main, it says so."""
    main, other = tmp_path / "main", tmp_path / "other"
    (main / "runs").mkdir(parents=True)
    shutil.copytree(SCRIPTS, other / "scripts/scheduler")
    shutil.copy(SCRIPTS.parent / "cerit_models.py", other / "scripts")
    _winapi.CreateJunction(str(main / "runs"), str(other / "runs"))
    command = [sys.executable, str(other / "scripts/scheduler/scheduler.py"), "list", "a b"]
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 1 and "is missing: the main checkout's scheduler" in result.stderr
    (main / "scripts/scheduler").mkdir(parents=True)
    (main / "scripts/scheduler/scheduler.py").write_text(
        "import os, sys; print(os.getcwd(), sys.argv[1:]); sys.exit(7)"
    )
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(main / ".venv")], check=True)
    result = subprocess.run(command, capture_output=True, text=True, cwd=other)
    assert (result.returncode, result.stdout.strip()) == (7, f"{other} ['list', 'a b']")


def test_typo_leaves_the_queue_unchanged(runs: Path) -> None:
    """SCHED-3"""
    with pytest.raises(SystemExit, match="repetitons"):
        add_run(runs, write_setup(runs.parent, "typo", "repetitons: 3\n"))
    assert load(runs) == State()


def test_reorder(runs: Path) -> None:
    """SCHED-2, 5: queued items only; ids are never reused."""
    state = State()
    for name in ("one", "two", "three"):
        state = add(state, Item(id=0, name=name, folder="."))
    state = replace(state, running=state.queued[0], queued=state.queued[1:])
    assert names(move(state, 3, 1)) == ["three", "two"]
    for change in (lambda: move(state, 1, 1), lambda: take(state, 1)):
        with pytest.raises(SystemExit, match="stop"):
            change()
    with pytest.raises(SystemExit, match="position"):
        move(state, 3, 3)
    state = add(take(state, 3)[1], Item(id=0, name="four", folder="."))
    assert [item.id for item in state.queued] == [2, 4]


def test_stop_and_continue(runs: Path) -> None:
    """SCHED-11, 13, 14: finished trials stay, the item can be moved, and it resumes in the same run dir."""
    add_run(runs, write_setup(runs.parent, "slow"))
    add_command(runs, "other", "pass")
    done = lambda s: s.running is not None and len(scheduler.finished_trials(runs, s.running)) >= 1  # noqa: E731
    steps_until(runs, done)
    stop(runs)
    state = one_step(runs)
    assert state.running is None and state.paused and names(state) == ["slow", "other"]
    stopped = state.queued[0]
    before = {path.name: path.stat().st_mtime_ns for path in runs.glob("slow-*/trials/*/outcome.json")}
    assert "interrupted" in log(runs, stopped)
    update(runs, lambda s: scheduler.resume(move(s, stopped.id, 2)))
    state = steps_until(runs, lambda s: len(s.finished) == 2)
    assert [item.name for item in state.finished] == ["other", "slow"]
    assert state.finished[1].run_dir == stopped.run_dir and len(list(runs.glob("slow-*"))) == 1
    assert len(scheduler.finished_trials(runs, state.finished[1])) == 4 and len(before) < 4


def test_stopped_command_starts_again_and_can_be_removed(runs: Path) -> None:
    """SCHED-5, 11, 14. The second stop comes while the command is still starting."""
    add_command(runs, "long", "import time; print('begin', flush=True); time.sleep(20); print('not stopped')")
    steps_until(runs, lambda s: s.running is not None and "begin" in log_or_empty(runs, s.running))
    stop(runs)
    update(runs, scheduler.resume)
    state = steps_until(runs, lambda s: s.running is not None)
    assert state.running is not None
    stop(runs)
    lines = log(runs, state.running).splitlines()
    assert lines.count("begin") == 2 and "not stopped" not in lines
    assert names(update(runs, lambda s: take(s, 1)[1])) == []


def log_or_empty(runs: Path, item: Item) -> str:
    return log(runs, item) if step.log_file(runs, item).exists() else ""


def test_failures(runs: Path) -> None:
    """SCHED-6, 9: one failure goes on, two quick ones in a row pause the queue; `requeue` puts one back."""
    add_run(runs, write_setup(runs.parent, "broken"))
    add_command(runs, "good", "pass")
    add_command(runs, "bad", "raise SystemExit(3)")
    item = replace(scheduler.command_item("missing", None, ["no-such-program"], runs.parent), id=0)
    update(runs, lambda state: add(state, item))
    add_command(runs, "last", "pass")
    state = steps_until(runs, lambda s: s.paused is not None)
    assert [(i.name, i.exit_code) for i in state.finished] == [("broken", 1), ("good", 0), ("bad", 3), ("missing", 127)]
    assert names(state) == ["last"]
    assert "an image is missing" in log(runs, state.finished[0])
    assert "can't start no-such-program" in log(runs, state.finished[3])
    assert names(requeue(state, 1)) == ["broken", "last"]


def test_started_by_hand_is_waited_for(runs: Path) -> None:
    """SCHED-8"""
    add_command(runs, "one", "pass")
    state = one_step(runs, tasklist=ONE_RUNNING)
    assert state.running is None and state.waiting and state.ask_again
    left = (datetime.fromisoformat(state.ask_again) - datetime.now()).total_seconds()
    assert 50 < left <= 60
    assert one_step(runs).running is None  # not looked again before that
    update(runs, lambda s: replace(s, ask_again="2026-01-01T00:00:00"))
    assert one_step(runs).running is not None


def test_item_outlives_crashing_steps_and_a_fixed_version_goes_on(runs: Path) -> None:
    """SCHED-16 to 18: every step is a new process with the code as it is now."""
    add_command(runs, "one", "import time; time.sleep(2); print('ended')")
    before = one_step(runs)
    broken = runs.parent / "scripts/scheduler"
    broken.mkdir(parents=True)
    (broken / "scheduler.py").write_text("raise ValueError('a bug')\n", encoding="utf-8")
    assert "a bug" in scheduler.run_step(runs.parent)
    assert load(runs) == before
    shutil.copytree(SCRIPTS, broken, dirs_exist_ok=True)
    shutil.copy(SCRIPTS.parent / "cerit_models.py", broken.parent)
    deadline = time.monotonic() + 20
    while not load(runs).finished and time.monotonic() < deadline:
        output = scheduler.run_step(runs.parent)
        time.sleep(0.1)
    assert "exit code 0" in output
    assert "ended" in log(runs, load(runs).finished[0])


def test_lost_item_is_first_again(runs: Path) -> None:
    """SCHED-15: after a reboot there is no holder and no exit code."""
    lost = Item(id=1, name="lost", folder=".", started="2026-01-01T00:00:00")
    update(runs, lambda _: State(next_id=3, running=lost, queued=(replace(lost, id=2, name="next", started=None),)))
    state = one_step(runs)
    assert names(state) == ["lost", "next"] and state.paused is None


def test_newer_or_broken_file_is_not_touched(runs: Path) -> None:
    """SCHED-19"""
    for text in ('{"format": 99}', "{"):
        (runs / "queue.json").write_text(text, encoding="utf-8")
        with pytest.raises(SystemExit, match="nothing was changed"):
            update(runs, lambda state: state)
        assert (runs / "queue.json").read_text(encoding="utf-8") == text


def test_two_commands_at_once_lose_nothing(runs: Path) -> None:
    """SCHED-1"""
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: update(runs, lambda s: add(s, Item(0, f"i{n}", "."))), range(20)))
    assert sorted(item.id for item in load(runs).queued) == list(range(1, 21))


def test_outage_then_new_checkpoint(runs: Path) -> None:
    """SCHED-22 to 24"""

    def outage() -> bytes:
        raise OSError("connection refused")

    add_run(runs, write_setup(runs.parent, "fast"))
    state = one_step(runs, reply=outage)
    assert state.running is None and state.waiting and "refused" in state.waiting
    assert one_step(runs).running is None  # not asked again before 5 minutes
    update(runs, lambda s: replace(s, ask_again="2026-01-01T00:00:00"))
    one_step(runs, reply=lambda: json.dumps({"data": []}).encode())
    state = update(runs, lambda s: replace(s, ask_again=None))
    assert state.waiting and "doesn't serve" in state.waiting
    state = one_step(runs, reply=lambda: answer(model_source="other"))
    assert state.running is None and state.paused and "other" in state.paused
    assert names(state) == ["fast"]


def test_smaller_change_is_kept_with_the_item(runs: Path) -> None:
    """SCHED-22, 23"""
    folder = runs / "queue/endpoint"
    folder.mkdir(parents=True)
    (folder / "20260101-000000-000000.json").write_bytes(answer(max_output_tokens=1))
    add_run(runs, write_setup(runs.parent, "fast"))
    state = one_step(runs, reply=lambda: answer(max_output_tokens=2))
    assert state.running is not None
    assert state.running.endpoint_changes == (f"{DS} model_info.max_output_tokens: 1 -> 2",)
    assert "endpoint: " in scheduler.list_text(runs, state, datetime.now())


def test_differences_never_show_a_possible_secret() -> None:
    """SCHED-22"""
    old = json.dumps({"data": [{"model_name": GLM, "litellm_params": {"api_key": "s1", "model": "x"}}]}).encode()
    new = old.replace(b"s1", b"s2").replace(b'"x"', b'"y"')
    other = json.dumps({"data": [*json.loads(new)["data"], {"model_name": "third"}]}).encode()
    changes = differences(deployments(old), deployments(other))
    assert changes == [
        f"{GLM} litellm_params.api_key: changed",
        f"{GLM} litellm_params.model: 'x' -> 'y'",
        "other models changed: third",
    ]


def test_estimates(runs: Path) -> None:
    """SCHED-26 to 28, 9: per task from earlier runs, scaled once 10 trials are finished."""
    earlier = runs / "archive/old-20260101-000000"
    earlier.mkdir(parents=True)
    write_setup(earlier, "setup")
    write_trial(earlier / "trials/a__r1", 10)
    write_trial(earlier / "trials/a__r2", 20)
    item = scheduler.run_item(runs, write_setup(runs.parent, "fast", repetitions=10), [sys.executable])
    now = datetime.now()
    assert item.task_minutes == {"a": 15}
    assert scheduler.hours_left(runs, item, now) == pytest.approx(20 * 15 / 2 / 60)  # b counts as the mean
    item = replace(item, run_dir="fast-1")
    for repetition in range(1, 11):
        write_trial(runs / f"fast-1/trials/a__r{repetition}", 30, "provider: 503" if repetition < 3 else None)
    assert scheduler.hours_left(runs, item, now) == pytest.approx(10 * 15 * 2 / 2 / 60)
    assert "10/20 trials" in scheduler.line(runs, item) and "2 error" in scheduler.line(runs, item)

    state = add(add(State(), Item(0, "guess", ".", hours=2)), Item(0, "unknown", "."))
    lines = scheduler.list_text(runs, add(state, item), now).splitlines()
    assert "2.0 h left, ends " in lines[1] and lines[1][-1] != "?"
    assert lines[2].endswith("ends ?") and lines[3].endswith("ends ?")


def test_second_worker_fails(runs: Path) -> None:
    """SCHED-7"""
    lock = scheduler.try_lock(runs / "queue/worker.lock")
    assert lock is not None
    with pytest.raises(SystemExit, match="already running"):
        scheduler.work(runs)
    lock.close()


def test_stopped_and_lost_count_as_neither_done_nor_failed() -> None:
    """SCHED-13, 15"""
    state = State(running=Item(1, "x", ".", started="2026-01-01T00:00:00"))
    for ended in (Ended(0, stopped=True), Ended(1, stopped=True), Ended(None)):
        settled = settle(state, ended, "2026-01-01T01:00:00")
        assert settled.finished == () and settled.queued[0].spent_minutes == 60


def alive(pid: int) -> bool:
    listing = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    return str(pid) in listing


def wait_until(reached: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 20
    while not reached():
        assert time.monotonic() < deadline
        time.sleep(0.1)


# Starts a process with its own hidden console, whose parent then ends: neither Ctrl-C nor a kill of the process tree
# reaches it. (Without any console, Windows Terminal would open a window for it.)
LEAVES_ONE_BEHIND = """
import subprocess, sys, time
middle = "import subprocess, sys; print(subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(90)'], creationflags=subprocess.CREATE_NO_WINDOW).pid)"
print(subprocess.run([sys.executable, "-c", middle], capture_output=True, text=True).stdout.strip(), flush=True)
"""


def test_nothing_outlives_an_item(runs: Path) -> None:
    """SCHED-30: whether the item ended by itself, its holder was ended in the Task Manager, or by `kill`."""
    add_command(runs, "ends", LEAVES_ONE_BEHIND)
    state = steps_until(runs, lambda s: bool(s.finished))
    left = int(log(runs, state.finished[0]))
    wait_until(lambda: not alive(left))

    add_command(runs, "stays", LEAVES_ONE_BEHIND + "time.sleep(90)")
    state = steps_until(runs, lambda s: s.running is not None and log_or_empty(runs, s.running).endswith("\n"))
    assert state.running is not None
    left = int(log(runs, state.running))
    assert alive(left)
    os.kill(int((runs / "queue/2.pid").read_text()), 9)
    wait_until(lambda: not alive(left))
    wait_until(lambda: not is_locked(runs / "queue/2.lock"))

    update(runs, lambda s: replace(s, running=None))
    add_command(runs, "killed", LEAVES_ONE_BEHIND + "time.sleep(90)")
    state = steps_until(runs, lambda s: s.running is not None and log_or_empty(runs, s.running).endswith("\n"))
    assert state.running is not None
    left = int(log(runs, state.running))
    kill(runs)
    wait_until(lambda: not alive(left))
    state = load(runs)
    assert state.running is None and state.paused and names(state) == ["killed"]


def test_kill_removes_only_its_own_containers(runs: Path) -> None:
    """SCHED-31"""
    add_run(runs, write_setup(runs.parent, "slow"))
    state = steps_until(runs, lambda s: s.running is not None and len(scheduler.finished_trials(runs, s.running)) >= 1)
    assert state.running is not None and state.running.run_dir is not None
    attempt = runs / state.running.run_dir / "trials/b__r2/attempt-1-0a"
    attempt.mkdir(parents=True)
    containers = runs / "containers.txt"
    containers.write_text(
        "c1 attempt-1-0a__env\nc2 attempt-1-0a__verifier__x\nc3 attempt-1-ff__env\nc4 database", "utf-8"
    )
    kill(runs)
    assert containers.read_text("utf-8").splitlines() == ["c3 attempt-1-ff__env", "c4 database"]
    update(runs, scheduler.resume)
    state = steps_until(runs, lambda s: bool(s.finished))
    assert len(scheduler.finished_trials(runs, state.finished[0])) == 4


@pytest.mark.parametrize("broken", ["", "{"])
def test_item_missing_from_the_queue(runs: Path, broken: str, capsys: pytest.CaptureFixture[str]) -> None:
    """SCHED-30, 32: queue.json was deleted or damaged while an item ran."""
    add_command(runs, "forgotten", "import time; time.sleep(90)")
    one_step(runs)
    wait_until(lambda: (runs / "queue/1.pid").exists())
    if broken:
        (runs / "queue.json").write_text(broken, encoding="utf-8")
        with pytest.raises(SystemExit, match="can't be read"):
            kill(runs)
    else:
        (runs / "queue.json").unlink()
        add_command(runs, "next", "pass")
        state = one_step(runs)
        assert state.running is None and state.waiting and "#1 still runs" in state.waiting
        assert "#1 STILL RUNS" in scheduler.list_text(runs, state, datetime.now())
        kill(runs)
        assert "outside the queue" in capsys.readouterr().out
        assert one_step(runs).running is not None
        steps_until(runs, lambda s: bool(s.finished))
    assert not is_locked(runs / "queue/1.lock")


def test_item_that_ignores_ctrl_c_is_killed(runs: Path) -> None:
    """SCHED-11: after the wait, which is 1 second here."""
    base = runs / "queue/1"
    base.parent.mkdir()
    code = "import signal, time; signal.signal(signal.SIGINT, signal.SIG_IGN); time.sleep(90)"
    arguments = [str(base), str(base.with_suffix(".log")), str(runs), "1", sys.executable, "-c", code]
    base.with_suffix(".stop").touch()
    command = [sys.executable, str(step.HOLDER), *arguments]
    subprocess.run(command, creationflags=subprocess.CREATE_NO_WINDOW, timeout=30)
    assert json.loads(base.with_suffix(".exit").read_text())["stopped"] is True


@pytest.mark.parametrize("end", [stop, kill])
def test_item_started_by_version_1(runs: Path, end: Callable[[Path], None]) -> None:
    """SCHED-19: everything works on an item that version 1 started. tests/scheduler_v1/ is a frozen copy: never
    update it. The arguments below are the ones version 1 passed to its holder."""
    v1 = TESTS / "scheduler_v1"
    write_setup(runs.parent, "slow")
    text = (v1 / "queue.json").read_text(encoding="utf-8")
    text = text.replace("FOLDER", runs.parent.as_posix()).replace("STARTED", now_text())
    (runs / "queue.json").write_text(text, encoding="utf-8")
    (runs / "queue").mkdir()
    base = runs / "queue/1"
    arguments = [str(base), str(runs / "queue/1-slow.log"), str(runs.parent), "300", *FAKE, "run", "slow.yaml"]
    subprocess.Popen([sys.executable, str(v1 / "holder.py"), *arguments], creationflags=subprocess.CREATE_NO_WINDOW)

    state = steps_until(runs, lambda s: s.running is not None and len(scheduler.finished_trials(runs, s.running)) >= 1)
    assert state.running is not None and state.running.run_dir is not None
    assert " now  #1   slow" in scheduler.list_text(runs, state, datetime.now())
    end(runs)
    state = load(runs)
    assert state.running is None and names(state) == ["slow", "grade"]
    assert names(update(runs, lambda s: scheduler.resume(move(s, 1, 2)))) == ["grade", "slow"]
    state = steps_until(runs, lambda s: len(s.finished) == 2)
    assert [item.name for item in state.finished] == ["grade", "slow"]
    assert len(scheduler.finished_trials(runs, state.finished[1])) == 4 and len(list(runs.glob("slow-*"))) == 1


def test_item_that_is_lost_at_every_start_pauses_the_queue(runs: Path) -> None:
    """SCHED-15: e.g. a new holder that crashes; without the pause it would be started forever."""
    state = State(running=Item(1, "x", ".", started="2026-01-01T00:00:00"))
    assert settle(state, Ended(None), "2026-01-01T00:00:40").paused
    assert settle(state, Ended(None), "2026-01-01T00:02:00").paused is None


def test_field_of_a_newer_version_is_left_out(runs: Path) -> None:
    """SCHED-19: a newer version of the same format was taken back."""
    add_command(runs, "one", "pass")
    data = json.loads((runs / "queue.json").read_text(encoding="utf-8"))
    data["new"] = data["queued"][0]["new"] = 1
    (runs / "queue.json").write_text(json.dumps(data), encoding="utf-8")
    assert names(load(runs)) == ["one"]
