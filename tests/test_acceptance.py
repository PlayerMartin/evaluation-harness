"""Tests for `evalharness accept` (specs/07-acceptance.md), with a fake Harbor and Docker."""

import json
import shutil
import sys
from pathlib import Path

import pytest
from gates.gate_helpers import evidence, make_task, trial

from evalharness import EvalHarnessError
from evalharness.acceptance import accept
from evalharness.acceptance.facts import read_task, task_benchmark
from evalharness.acceptance.shared import patch_paths
from evalharness.acceptance.verdict import judge
from evalharness.benchmarks.sanity.datasets import SANITY_TASKS
from evalharness.cli import main
from evalharness.dataset import read_excluded, write_excluded

FAKE_HARBOR = Path(__file__).with_name("fake_harbor_accept.py")
FAKE_DOCKER = Path(__file__).with_name("fake_docker.py")
LIVE = "swe-bench-live-multilang"
BASE = "a" * 40
GOLD_PATCH = """diff --git a/src/lib.js b/src/lib.js
--- a/src/lib.js
+++ b/src/lib.js
@@ -1 +1 @@
-const x = 1;
+const x = 2;
"""
TEST_PATCH = """diff --git a/test/lib.test.js b/test/lib.test.js
--- a/test/lib.test.js
+++ b/test/lib.test.js
@@ -1 +1,2 @@
 import { x } from '../src/lib';
+it('fixes the bug', () => {});
"""
WRONG_HEAD = f"acceptance-head: {'b' * 40}\n"


def write_task(tasks: Path, task_id: str, instruction: str = "Fix the bug.") -> None:
    """A SWE-bench-Live task dir as `prepare` writes it (SBL-5)."""
    task = tasks / task_id
    for sub in ("environment", "solution", "tests"):
        (task / sub).mkdir(parents=True)
    toml = (
        f'schema_version = "1.4"\n\n[task]\nname = "swe-bench-live/{task_id}"\n\n'
        f'[metadata]\nrepo = "org/{task_id}"\nbase_commit = "{BASE}"\n\n'
        '[verifier]\nnetwork_mode = "public"\ntimeout_sec = 3000.0\n'
    )
    files = {
        "task.toml": toml,
        "instruction.md": instruction,
        "environment/Dockerfile": f"FROM registry.example/{task_id.lower()}\nRUN true\n",
        "solution/solution.patch": GOLD_PATCH,
        "solution/solve.sh": "#!/bin/bash\n",
        "tests/test.patch": TEST_PATCH,
        "tests/config.json": json.dumps({"instance_id": task_id}),
    }
    for name, text in files.items():
        (task / name).write_text(text, encoding="utf-8", newline="\n")


def add_task(project: Path, task_id: str, instruction: str = "Fix the bug.") -> None:
    write_task(project / "datasets" / LIVE / "tasks", task_id, instruction)
    with (project / "datasets" / LIVE / "index.jsonl").open("a", encoding="utf-8", newline="\n") as index:
        index.write(json.dumps({"id": task_id, "stratum": "ts"}) + "\n")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A prepared Live dataset of 2 tasks, a fake Harbor scenario file and fake Docker state."""
    (tmp_path / "datasets" / LIVE).mkdir(parents=True)
    (tmp_path / "datasets" / LIVE / "index.jsonl").write_text("", encoding="utf-8", newline="\n")
    for task_id in ("org__a-1", "org__b-2"):
        add_task(tmp_path, task_id)
    (tmp_path / "docker").mkdir()
    scenarios(tmp_path, {})
    return tmp_path


def scenarios(project: Path, data: dict[str, object]) -> None:
    (project / "scenarios.json").write_text(json.dumps(data), encoding="utf-8")


def trial_scenarios(project: Path, by_task: dict[str, dict[str, object]]) -> None:
    scenarios(project, {"trials": by_task})


def run_accept(project: Path, resume: Path | None = None, regrade: Path | None = None) -> str:
    harbor = [sys.executable, str(FAKE_HARBOR), str(project / "scenarios.json")]
    docker = [sys.executable, str(FAKE_DOCKER), str(project / "docker")]
    if regrade is not None:
        return accept.regrade(regrade, project / "datasets", harbor)
    if resume is not None:
        return accept.resume(resume, 2, project / "datasets", harbor, docker)
    return accept.start(LIVE, 2, project / "runs", project / "datasets", harbor, docker)


def run_dir(project: Path) -> Path:
    return next((project / "runs").iterdir())


def records(project: Path) -> dict[str, dict]:
    lines = (run_dir(project) / "acceptance.jsonl").read_text(encoding="utf-8").splitlines()
    return {json.loads(line)["task"]: json.loads(line) for line in lines}


def accepted(project: Path) -> dict:
    return json.loads((run_dir(project) / "accepted.json").read_text(encoding="utf-8"))


def excluded(project: Path) -> dict[str, str]:
    return read_excluded(project / "datasets" / LIVE)


def docker_calls(project: Path) -> list[list[str]]:
    lines = (project / "docker" / "calls.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def trial_names(project: Path, task_id: str) -> list[str]:
    return sorted(d.name.rsplit("-", 1)[0] for d in (run_dir(project) / "trials" / task_id).iterdir())


def test_pass(project: Path) -> None:
    """ACC-3, 6, 7, 15, 28, 29: every gate passes -> `pass`; 4 gold and 4 no-op trials; images removed."""
    summary = run_accept(project)
    assert "2 pass, 0 drop, 0 undecided" in summary
    assert accepted(project) == {"pass": ["org__a-1", "org__b-2"], "drop": {}, "undecided": {}}
    assert trial_names(project, "org__a-1") == [
        "gold-1",
        "gold-2",
        "gold-3",
        "gold-4",
        "nop-1",
        "nop-2",
        "nop-3",
        "nop-4",
    ]
    assert records(project)["org__a-1"]["head"] == BASE
    calls = docker_calls(project)
    assert ["image", "rm", "--force", "registry.example/org__a-1"] in calls
    assert excluded(project) == {}


def test_gold_flaky(project: Path) -> None:
    """Gold flaky (ACC-3, 6): online rewards 1.0, 1.0, 0.0 -> `drop`, in excluded.json."""
    trial_scenarios(project, {"org__a-1": {"gold-3": {"reward": 0.0}}})
    run_accept(project)
    assert records(project)["org__a-1"]["verdict"] == "drop"
    assert excluded(project) == {"org__a-1": "Gold fails (ACC-6)"}


def test_gold_broken(project: Path) -> None:
    """Gold broken (ACC-3, 6, 28): reward 0.0 -> `drop`, no further runs."""
    trial_scenarios(project, {"org__a-1": {"gold-1": {"reward": 0.0}}})
    run_accept(project)
    assert accepted(project)["drop"] == {"org__a-1": ["Gold fails (ACC-6)"]}
    assert trial_names(project, "org__a-1") == ["gold-1"]


def test_nop_passes(project: Path) -> None:
    """No-op passes (ACC-3, 7, 15): reward 1.0 -> `drop`; excluded.json gains it, other entries kept."""
    write_excluded(project / "datasets" / LIVE, {"org__old-9": "manual"})
    trial_scenarios(project, {"org__a-1": {"nop-1": {"reward": 1.0}}})
    run_accept(project)
    assert excluded(project) == {"org__a-1": "No-op passes (ACC-7)", "org__old-9": "manual"}


def test_nop_flaky(project: Path) -> None:
    """No-op flaky (ACC-7, 28): no-op rewards 0.0, 0.0, 1.0 -> `drop`; the fourth no-op run doesn't run."""
    trial_scenarios(project, {"org__a-1": {"nop-3": {"reward": 1.0}}})
    run_accept(project)
    assert accepted(project)["drop"] == {"org__a-1": ["No-op passes (ACC-7)"]}
    assert trial_names(project, "org__a-1")[-3:] == ["nop-1", "nop-2", "nop-3"]


def test_pull_fails(project: Path) -> None:
    """Pull fails (ACC-3, 5): `docker pull` fails 3 times -> `drop`; no trial runs."""
    (project / "docker" / "pull-fails.json").write_text(json.dumps(["registry.example/org__a-1"]), encoding="utf-8")
    run_accept(project)
    assert accepted(project)["drop"] == {"org__a-1": ["Image unavailable (ACC-5)"]}
    assert not (run_dir(project) / "trials" / "org__a-1").exists()
    calls = docker_calls(project)
    assert calls.count(["pull", "registry.example/org__a-1"]) == 3


def test_wrong_head(project: Path) -> None:
    """Wrong HEAD (ACC-5, 28): the first no-op run prints another commit -> `drop`, naming both; no further runs."""
    trial_scenarios(project, {"org__a-1": {"nop-1": {"oracle": WRONG_HEAD}}})
    run_accept(project)
    reason = f"Bad image (ACC-5): HEAD {'b' * 40} is not the base {BASE}"
    assert accepted(project)["drop"] == {"org__a-1": [reason]}
    assert excluded(project) == {"org__a-1": reason}
    assert trial_names(project, "org__a-1") == ["gold-1", "gold-2", "gold-3", "gold-4", "nop-1"]


def test_precedence() -> None:
    """Precedence (ACC-3): a drop reason and an undecided reason -> `drop`, with only the drop's reasons."""
    timeout = trial("gold-2", None, outcome="verifier timeout", error="VerifierTimeoutError")
    result = judge(make_task(), evidence(trial("gold-1", 0.0), timeout))
    assert (result.verdict, result.reasons) == ("drop", ("Gold fails (ACC-6)",))


def test_static_drop(project: Path) -> None:
    """Static drop (ACC-3, 11, 28, 33): embedded media and a gold patch without JS/TS -> `drop` with both reasons,
    in excluded.json; no pull and no trial."""
    add_task(project, "org__c-3", instruction="Broken, see <img src=x>.")
    (project / "datasets" / LIVE / "tasks" / "org__c-3" / "solution" / "solution.patch").write_text(
        GOLD_PATCH.replace("src/lib.js", "src/lib.py"), encoding="utf-8", newline="\n"
    )
    run_accept(project)
    reasons = ["Embedded media (ACC-11)", "Language scope (ACC-33): the gold patch changes no JS/TS file"]
    assert accepted(project)["drop"] == {"org__c-3": reasons}
    assert excluded(project) == {"org__c-3": "; ".join(reasons)}
    assert not (run_dir(project) / "trials" / "org__c-3").exists()
    assert ["pull", "registry.example/org__c-3"] not in docker_calls(project)


def test_lint(project: Path) -> None:
    """ACC-4, 28: a lint finding -> `drop`, naming it; no trial."""
    scenarios(project, {"lint": {"org__b-2": ["shared-verifier"]}})
    run_accept(project)
    assert accepted(project)["drop"] == {"org__b-2": ["Invalid task files (ACC-4): shared-verifier: fake finding"]}
    assert not (run_dir(project) / "trials" / "org__b-2").exists()


def test_infrastructure(project: Path) -> None:
    """Infrastructure (ACC-3, 30): every try of a gold run ends in an exception -> `undecided` after 3 tries."""
    trial_scenarios(project, {"org__a-1": {"gold-1": {"exception": "RuntimeError", "reward": None}}})
    run_accept(project)
    assert accepted(project)["undecided"] == {"org__a-1": ["Infrastructure (ACC-30): gold-1: RuntimeError"]}
    assert len(list((run_dir(project) / "trials" / "org__a-1").iterdir())) == 3
    assert excluded(project) == {}


def test_verifier_timeout(project: Path) -> None:
    """Verifier timeout (ACC-30): -> `undecided` after that one try."""
    trial_scenarios(project, {"org__a-1": {"gold-1": {"exception": "VerifierTimeoutError", "reward": None}}})
    run_accept(project)
    assert accepted(project)["undecided"] == {"org__a-1": ["Verifier timeout (ACC-30): gold-1: VerifierTimeoutError"]}
    assert len(list((run_dir(project) / "trials" / "org__a-1").iterdir())) == 1


def test_healthcheck(project: Path) -> None:
    """Healthcheck (ACC-5, 28, 30): every try ends in HealthcheckError -> `drop`; no further runs."""
    trial_scenarios(project, {"org__a-1": {"gold-1": {"exception": "HealthcheckError", "reward": None}}})
    run_accept(project)
    reason = "Bad image (ACC-5): healthcheck failed in every try of gold-1"
    assert accepted(project)["drop"] == {"org__a-1": [reason]}
    assert trial_names(project, "org__a-1") == ["gold-1", "gold-1", "gold-1"]


def test_resume(project: Path) -> None:
    """Resume (ACC-16): only tasks whose last verdict is `undecided`, or without a line, run again."""
    trial_scenarios(project, {"org__a-1": {"gold-1": {"exception": "VerifierTimeoutError", "reward": None}}})
    run_accept(project)
    trial_scenarios(project, {})
    add_task(project, "org__c-3")
    run_accept(project, resume=run_dir(project))
    lines = (run_dir(project) / "acceptance.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["task"] for line in lines].count("org__b-2") == 1
    assert accepted(project)["pass"] == ["org__a-1", "org__b-2", "org__c-3"]


def test_resume_keeps_runs(project: Path) -> None:
    """Resume keeps runs (ACC-16): `undecided` at nop-2 -> its rewarded runs are kept, nop-2 to nop-4 run."""
    trial_scenarios(project, {"org__a-1": {"nop-2": {"exception": "RuntimeError", "reward": None}}})
    run_accept(project)
    kept = [t["dir"] for t in last_line(project, "org__a-1")["trials"] if t["outcome"] == "reward"]
    trial_scenarios(project, {})
    run_accept(project, resume=run_dir(project))
    line = last_line(project, "org__a-1")
    assert line["verdict"] == "pass"
    assert [t["name"] for t in line["trials"]] == [
        "gold-1",
        "gold-2",
        "gold-3",
        "gold-4",
        "nop-1",
        "nop-2",
        "nop-3",
        "nop-4",
    ]
    assert [t["dir"] for t in line["trials"][:5]] == kept
    assert trial_names(project, "org__a-1").count("gold-1") == 1
    assert trial_names(project, "org__a-1").count("nop-2") == 4  # 3 tries with errors, then 1 with a reward


def test_resume_runs_left(project: Path) -> None:
    """Resume runs left (ACC-16): a `pass` without nop-4, as a rule asking for more runs leaves it -> only nop-4
    runs; a `drop` stays as it is."""
    trial_scenarios(project, {"org__b-2": {"gold-1": {"reward": 0.0}}})
    run_accept(project)
    lines_path = run_dir(project) / "acceptance.jsonl"
    lines = [json.loads(line) for line in lines_path.read_text(encoding="utf-8").splitlines()]
    for line in lines:
        line["trials"] = [t for t in line["trials"] if t["name"] != "nop-4"]
    lines_path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8", newline="\n")
    shutil.rmtree(next((run_dir(project) / "trials" / "org__a-1").glob("nop-4-*")))
    run_accept(project, resume=run_dir(project))
    assert trial_names(project, "org__a-1").count("nop-4") == 1
    assert [t["name"] for t in last_line(project, "org__a-1")["trials"]][-1] == "nop-4"
    assert trial_names(project, "org__b-2") == ["gold-1"]
    assert accepted(project)["pass"] == ["org__a-1"]


def trial_dirs(project: Path) -> list[Path]:
    return sorted(d for d in (run_dir(project) / "trials").glob("*/*"))


def last_line(project: Path, task_id: str) -> dict:
    lines = (run_dir(project) / "acceptance.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if json.loads(line)["task"] == task_id][-1]


def test_regrade(project: Path) -> None:
    """Regrade (ACC-32): judged again from the trials' evidence, without a trial or a Docker call."""
    trial_scenarios(project, {"org__a-1": {"nop-1": {"oracle": WRONG_HEAD}}})
    run_accept(project)
    assert list(accepted(project)["drop"]) == ["org__a-1"]
    before = trial_dirs(project)
    calls = docker_calls(project)
    # Stands in for a fixed gate: the HEAD now reads as it should.
    nop_dir = next((run_dir(project) / "trials" / "org__a-1").glob("nop-1-*"))
    (nop_dir / "agent" / "oracle.txt").write_text(f"acceptance-head: {BASE}\n", encoding="utf-8", newline="\n")
    summary = run_accept(project, regrade=run_dir(project))
    assert "2 pass" in summary
    assert accepted(project)["pass"] == ["org__a-1", "org__b-2"]
    line = last_line(project, "org__a-1")
    assert line["regraded"] is True
    assert [t["name"] for t in line["trials"]] == ["gold-1", "gold-2", "gold-3", "gold-4", "nop-1"]
    assert trial_dirs(project) == before
    assert docker_calls(project) == calls


def test_regrade_keeps_outcomes(project: Path) -> None:
    """Regrade keeps outcomes (ACC-32): a drop stays `drop`, an undecided `undecided`, a task without a line none."""
    trial_scenarios(
        project,
        {"org__a-1": {"gold-1": {"reward": 0.0}}, "org__b-2": {"gold-1": {"exception": "VerifierTimeoutError"}}},
    )
    run_accept(project)
    add_task(project, "org__c-3")
    run_accept(project, regrade=run_dir(project))
    assert accepted(project)["drop"] == {"org__a-1": ["Gold fails (ACC-6)"]}
    assert list(accepted(project)["undecided"]) == ["org__b-2"]
    assert last_line(project, "org__b-2")["regraded"] is True
    assert "org__c-3" not in records(project)
    assert excluded(project) == {"org__a-1": "Gold fails (ACC-6)"}


def test_regrade_moved_run(project: Path) -> None:
    """Regrade moved run (ACC-32): the trial dirs are found in the run dir's new place."""
    trial_scenarios(project, {"org__a-1": {"nop-1": {"oracle": WRONG_HEAD}}})
    run_accept(project)
    moved = project / "runs" / "archive" / run_dir(project).name
    moved.parent.mkdir()
    run_dir(project).rename(moved)
    run_accept(project, regrade=moved)
    result = json.loads((moved / "accepted.json").read_text(encoding="utf-8"))
    assert result["drop"] == {"org__a-1": [f"Bad image (ACC-5): HEAD {'b' * 40} is not the base {BASE}"]}
    assert result["pass"] == ["org__b-2"]


def test_regrade_missing_trial(project: Path) -> None:
    """Regrade missing trial (ACC-32): a trial dir is gone -> fails naming task and dir; nothing written."""
    run_accept(project)
    gone = next((run_dir(project) / "trials" / "org__b-2").glob("gold-2-*"))
    shutil.rmtree(gone)
    lines = (run_dir(project) / "acceptance.jsonl").read_text(encoding="utf-8")
    result = (run_dir(project) / "accepted.json").read_text(encoding="utf-8")
    with pytest.raises(EvalHarnessError, match=f"task org__b-2: trial dir .*{gone.name} not found"):
        run_accept(project, regrade=run_dir(project))
    assert (run_dir(project) / "acceptance.jsonl").read_text(encoding="utf-8") == lines
    assert (run_dir(project) / "accepted.json").read_text(encoding="utf-8") == result


@pytest.mark.parametrize("dataset", SANITY_TASKS)
def test_derived_dataset(tmp_path: Path, dataset: str) -> None:
    """Derived dataset (ACC-26): a derived dataset's task from Live is read with Live's facts."""
    write_task(tmp_path, "org__a-1")
    assert task_benchmark(dataset, LIVE) == LIVE
    task = read_task(task_benchmark(dataset, LIVE), tmp_path / "org__a-1")
    assert (task.repo_dir, task.base_commit, task.image) == ("/testbed", BASE, "registry.example/org__a-1")
    assert (task.gold_paths, task.test_paths) == (("src/lib.js",), ("test/lib.test.js",))


def test_cli_needs_one_target(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """ACC-27: none or two of a benchmark, --resume and --regrade -> exit 1 with a message."""
    assert main(["accept"]) == 1
    assert "one of a benchmark, --resume <run-dir> or --regrade <run-dir>" in capsys.readouterr().err
    assert main(["accept", "--resume", "runs/x", "--regrade", "runs/x"]) == 1
    assert "one of a benchmark" in capsys.readouterr().err


def test_patch_paths(tmp_path: Path) -> None:
    """ACC-28, 33: a quoted path loses its quotes; a cut-off hunk fails the task, naming it."""
    quoted = 'diff --git "a/t/\\303\\274.js" "b/t/\\303\\274.js"\n--- "a/t/\\303\\274.js"\n+++ "b/t/\\303\\274.js"\n'
    assert patch_paths(quoted + "@@ -1 +1 @@\n-x\n+y\n") == ("t/\\303\\274.js",)
    write_task(tmp_path, "org__a-1")
    (tmp_path / "org__a-1" / "solution" / "solution.patch").write_text(
        GOLD_PATCH.replace("@@ -1 +1 @@", "@@ -1,3 +1,3 @@"), encoding="utf-8", newline="\n"
    )
    with pytest.raises(EvalHarnessError, match="task org__a-1"):
        read_task(LIVE, tmp_path / "org__a-1")
