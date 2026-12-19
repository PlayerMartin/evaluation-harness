"""Tests for `evalharness accept` (specs/07-acceptance.md), with a fake Harbor and Docker."""

import json
import shutil
import sys
from pathlib import Path

import pytest
from gates.gate_helpers import make_task

from evalharness import EvalHarnessError
from evalharness.acceptance import accept
from evalharness.acceptance.copies import nop_copy
from evalharness.acceptance.entity import AcceptanceTask, Commands, Evidence
from evalharness.acceptance.facts import read_task, task_benchmark
from evalharness.acceptance.shared import parse_patch
from evalharness.acceptance.verdict import judge
from evalharness.benchmarks.deepswe import acceptance as deepswe_acceptance
from evalharness.benchmarks.deepswe import adapter as deepswe
from evalharness.cli import main
from evalharness.dataset import read_excluded, write_excluded

FAKE_HARBOR = Path(__file__).with_name("fake_harbor_accept.py")
FAKE_DOCKER = Path(__file__).with_name("fake_docker.py")
LIVE = "swe-bench-live-multilang"
BASE = "a" * 40
F2P = ["suite > fixes the bug"]
P2P = ["suite > keeps working"]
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


def write_task(
    tasks: Path, task_id: str, instruction: str = "Fix the bug.", f2p: list[str] = F2P, p2p: list[str] = P2P
) -> None:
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
        "tests/config.json": json.dumps({"instance_id": task_id, "FAIL_TO_PASS": f2p, "PASS_TO_PASS": p2p}),
    }
    for name, text in files.items():
        (task / name).write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A prepared Live dataset of 2 tasks, a fake Harbor scenario file and fake Docker state."""
    dataset = tmp_path / "datasets" / LIVE
    for task_id in ("org__a-1", "org__b-2"):
        write_task(dataset / "tasks", task_id)
    index = "".join(json.dumps({"id": t, "stratum": "ts"}) + "\n" for t in ("org__a-1", "org__b-2"))
    (dataset / "index.jsonl").write_text(index, encoding="utf-8", newline="\n")
    (tmp_path / "docker").mkdir()
    scenarios(tmp_path, {})
    return tmp_path


def scenarios(project: Path, data: dict[str, object]) -> None:
    (project / "scenarios.json").write_text(json.dumps(data), encoding="utf-8")


def trial_scenarios(project: Path, by_task: dict[str, dict[str, object]]) -> None:
    scenarios(project, {"trials": by_task})


def run_accept(project: Path, resume: Path | None = None, regrade: Path | None = None) -> str:
    commands = Commands(
        harbor=[sys.executable, str(FAKE_HARBOR)],
        docker=[sys.executable, str(FAKE_DOCKER), str(project / "docker")],
        environ={"FAKE_HARBOR_SCENARIOS": str(project / "scenarios.json")},
    )
    if regrade is not None:
        return accept.regrade(regrade, project / "datasets", commands)
    if resume is not None:
        return accept.resume(resume, 2, project / "datasets", commands)
    return accept.start(LIVE, 2, project / "runs", project / "datasets", commands)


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


def gate_reasons(task: AcceptanceTask) -> list[str]:
    """The reasons of every gate that needs no trial."""
    evidence = Evidence(lint_findings=(), duplicates=(), pull_error=None, trials=(), probe=None, nop_results=None)
    return list(judge(task, evidence, None).reasons)


def test_pass(project: Path) -> None:
    """ACC-3, 6, 7, 15, 28, 29: every gate passes -> `pass`; 4 gold, no-op, offline trials; images removed."""
    summary = run_accept(project)
    assert "2 pass" in summary
    assert accepted(project)["pass"] == ["org__a-1", "org__b-2"]
    names = sorted(d.name.rsplit("-", 1)[0] for d in (run_dir(project) / "trials" / "org__a-1").iterdir())
    assert names == ["gold-1", "gold-2", "gold-3", "gold-4", "nop-1", "offline-1"]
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
    assert [d.name.rsplit("-", 1)[0] for d in (run_dir(project) / "trials" / "org__a-1").iterdir()] == ["gold-1"]


def test_verifier_already_offline(project: Path) -> None:
    """Gate edge cases (ACC-6): a task whose verifier is already offline runs no offline trial."""
    toml = project / "datasets" / LIVE / "tasks" / "org__a-1" / "task.toml"
    offline = toml.read_text(encoding="utf-8").replace('network_mode = "public"', 'network_mode = "no-network"')
    toml.write_text(offline, encoding="utf-8", newline="\n")
    run_accept(project)
    names = sorted(d.name.rsplit("-", 1)[0] for d in (run_dir(project) / "trials" / "org__a-1").iterdir())
    assert names == ["gold-1", "gold-2", "gold-3", "gold-4", "nop-1"]
    assert accepted(project)["pass"] == ["org__a-1", "org__b-2"]


def test_gold_needs_network(project: Path) -> None:
    """Gold needs network (ACC-6): online 1.0 four times, offline 0.0 -> `review`."""
    trial_scenarios(project, {"org__a-1": {"offline-1": {"reward": 0.0}}})
    run_accept(project)
    assert accepted(project)["review"] == {"org__a-1": ["Gold needs network (ACC-6)"]}
    assert excluded(project) == {}


def test_nop_passes(project: Path) -> None:
    """No-op passes (ACC-3, 7, 15): reward 1.0 -> `drop`; excluded.json gains it, other entries kept."""
    write_excluded(project / "datasets" / LIVE, {"org__old-9": "manual"})
    trial_scenarios(project, {"org__a-1": {"nop-1": {"reward": 1.0}}})
    run_accept(project)
    assert excluded(project) == {"org__a-1": "No-op passes (ACC-7)", "org__old-9": "manual"}


def test_pull_fails(project: Path) -> None:
    """Pull fails (ACC-3, 5): `docker pull` fails 3 times -> `drop`; no trial runs."""
    (project / "docker" / "pull-fails.json").write_text(json.dumps(["registry.example/org__a-1"]), encoding="utf-8")
    run_accept(project)
    assert accepted(project)["drop"] == {"org__a-1": ["Image unavailable (ACC-5)"]}
    assert not (run_dir(project) / "trials" / "org__a-1").exists()
    calls = docker_calls(project)
    assert calls.count(["pull", "registry.example/org__a-1"]) == 3


def test_precedence(project: Path) -> None:
    """Precedence (ACC-3): a drop reason and a review reason -> `drop`, both kept."""
    write_task(project / "datasets" / LIVE / "tasks", "org__c-3", instruction="See ![screen](https://x/a.png)")
    with (project / "datasets" / LIVE / "index.jsonl").open("a", encoding="utf-8", newline="\n") as index:
        index.write(json.dumps({"id": "org__c-3", "stratum": "ts"}) + "\n")
    trial_scenarios(project, {"org__c-3": {"gold-1": {"reward": 0.0}}})
    run_accept(project)
    assert accepted(project)["drop"] == {"org__c-3": ["Gold fails (ACC-6)", "Embedded media (ACC-11)"]}
    assert excluded(project) == {"org__c-3": "Gold fails (ACC-6)"}


def test_f2p_passes_without_fix(project: Path) -> None:
    """F2P passes without the fix (ACC-18): -> `review`, naming the test."""
    status = {F2P[0]: "PASSED", P2P[0]: "PASSED"}
    trial_scenarios(project, {"org__a-1": {"nop-1": {"status": status}}})
    run_accept(project)
    assert accepted(project)["review"] == {"org__a-1": [f"Wrong labels (ACC-18): F2P passes without the fix: {F2P[0]}"]}


def test_p2p_fails_without_fix(project: Path) -> None:
    """P2P fails without the fix (ACC-18): a P2P test missing in the no-op run -> `review`."""
    trial_scenarios(project, {"org__a-1": {"nop-1": {"status": {F2P[0]: "FAILED"}}}})
    run_accept(project)
    assert accepted(project)["review"] == {"org__a-1": [f"Wrong labels (ACC-18): P2P fails without the fix: {P2P[0]}"]}


def test_shipped_changes_saved(tmp_path: Path) -> None:
    """Shipped changes (ACC-24): the no-op's probe saves the shipped diff, lockfiles left out, to agent/."""
    write_task(tmp_path, "org__a-1")
    task = read_task(LIVE, tmp_path / "org__a-1")
    solve = (nop_copy(task, tmp_path / "nop") / "solution" / "solve.sh").read_text(encoding="utf-8")
    lockfiles = ("package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb")
    excludes = " ".join(f"':(exclude,glob)**/{name}'" for name in lockfiles)
    diff = "/logs/agent/acceptance-shipped.diff"
    assert f"g diff --binary HEAD -- . {excludes} > {diff}\n[ -s {diff} ] || rm -f {diff}\n" in solve


def test_deepswe_stripped_ids(tmp_path: Path) -> None:
    """DSW-10: a config id ending in a space matches the grader's stripped `[p2p] <id>`; a missing test fails."""
    tests = [{"name": "[f2p] a", "status": "passed"}, {"name": "[p2p] b for chrome", "status": "passed"}]
    (tmp_path / "ctrf.json").write_text(json.dumps({"results": {"tests": tests}}), encoding="utf-8", newline="\n")
    task = make_task(benchmark=deepswe.NAME, f2p=("a",), p2p=("b for chrome ", "c"))
    assert deepswe_acceptance.graded_results(task, tmp_path) == {
        "f2p:a": True,
        "p2p:b for chrome ": True,
        "p2p:c": False,
    }


def test_static_flags() -> None:
    """Static flags (ACC-10–13, 19–22): each gate's pattern is flagged; the plain task is not."""
    assert gate_reasons(make_task()) == []
    assert gate_reasons(make_task(instruction="Repro: https://stackblitz.com/edit/x")) == []  # ACC-11
    gold = """diff --git a/src/version.ts b/src/version.ts
new file mode 100644
--- /dev/null
+++ b/src/version.ts
@@ -0,0 +1,2 @@
+export function parseVersion(text: string) {}
+export const RULE = { name: "No Unused Things" };
diff --git a/package.json b/package.json
--- a/package.json
+++ b/package.json
@@ -1 +1 @@
-    "lodash": "^4.0.0",
+    "lodash": "^4.1.0",
"""
    test = """diff --git a/test/version.test.ts b/test/version.test.ts
--- /dev/null
+++ b/test/version.test.ts
@@ -0,0 +1,2 @@
+import { parseVersion } from '../src/version';
+test('parses versions', () => parseVersion('1'));
diff --git a/test/__snapshots__/a.snap b/test/__snapshots__/a.snap
--- a/test/__snapshots__/a.snap
+++ b/test/__snapshots__/a.snap
@@ -1 +1 @@
-a
+b
diff --git a/src/setup.js b/src/setup.js
--- a/src/setup.js
+++ b/src/setup.js
@@ -1 +1 @@
-a
+b
"""
    task = make_task(
        gold_patch=gold,
        test_patch=test,
        f2p=("No Unused Things > reports",),
        instruction="It breaks: https://github.com/user-attachments/assets/1a2b\nhttps://stackblitz.com/edit/x\n"
        + "+export function parseVersion(text: string) {}\nSee src/version.ts.\n",
    )
    assert gate_reasons(task) == [  # the instruction names parseVersion and its file, so nothing is hidden
        "Embedded media (ACC-11)",
        "Solution in the instruction (ACC-12)",
        "Patch scope (ACC-13): test patch changes src/setup.js",
        "New tests not graded (ACC-19)",
        "Ids defined by the fix (ACC-20): No Unused Things",
        "Snapshots (ACC-21): test/__snapshots__/a.snap",
        "Dependency change (ACC-22)",
    ]
    graded = ("version.test.ts > parses versions",)
    hidden = make_task(gold_patch=gold, test_patch=test, f2p=graded, instruction="Fix it.")
    assert "Hidden interface (ACC-10): parseVersion, src/version.ts" in gate_reasons(hidden)


def test_definition_flags_only(project: Path) -> None:
    """Definition flags only (ACC-3, 11, 14): flagged, every trial gate passes -> `review`, never `drop`."""
    (project / "datasets" / LIVE / "tasks" / "org__a-1" / "instruction.md").write_text(
        "Broken, see <img src=x>.", encoding="utf-8", newline="\n"
    )
    run_accept(project)
    assert accepted(project)["review"] == {"org__a-1": ["Embedded media (ACC-11)"]}
    assert excluded(project) == {}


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
    """Healthcheck (ACC-30, 5, 28): every try ends in HealthcheckError -> `review`; no further runs."""
    trial_scenarios(project, {"org__a-1": {"gold-1": {"exception": "HealthcheckError", "reward": None}}})
    run_accept(project)
    assert accepted(project)["review"] == {"org__a-1": ["Bad image (ACC-5): healthcheck failed in every try of gold-1"]}
    names = [d.name.rsplit("-", 1)[0] for d in (run_dir(project) / "trials" / "org__a-1").iterdir()]
    assert names == ["gold-1", "gold-1", "gold-1"]


def test_headroom(project: Path) -> None:
    """ACC-9: a gold verifier over half the timeout -> `review`."""
    trial_scenarios(project, {"org__a-1": {"gold-2": {"verifier_seconds": 1560}}})
    run_accept(project)
    assert accepted(project)["review"] == {"org__a-1": ["Slow verifier (ACC-9): 1560 s of 3000 s"]}


def test_lint(project: Path) -> None:
    """ACC-4: a lint finding -> `review`, naming it."""
    scenarios(project, {"lint": {"org__b-2": ["shared-verifier"]}})
    run_accept(project)
    assert accepted(project)["review"] == {"org__b-2": ["Invalid task files (ACC-4): shared-verifier: fake finding"]}


def test_resume(project: Path) -> None:
    """Resume (ACC-16): only tasks whose last verdict is `undecided` run again."""
    trial_scenarios(project, {"org__a-1": {"gold-1": {"exception": "VerifierTimeoutError", "reward": None}}})
    run_accept(project)
    trial_scenarios(project, {})
    run_accept(project, resume=run_dir(project))
    lines = (run_dir(project) / "acceptance.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["task"] for line in lines].count("org__b-2") == 1
    assert accepted(project)["pass"] == ["org__a-1", "org__b-2"]


def trial_dirs(project: Path) -> list[Path]:
    return sorted(d for d in (run_dir(project) / "trials").glob("*/*"))


def last_line(project: Path, task_id: str) -> dict:
    lines = (run_dir(project) / "acceptance.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if json.loads(line)["task"] == task_id][-1]


def test_regrade(project: Path) -> None:
    """Regrade (ACC-32): judged again from the trials' evidence, without a trial or a Docker call."""
    trial_scenarios(project, {"org__a-1": {"nop-1": {"status": {F2P[0]: "FAILED"}}}})
    run_accept(project)
    assert list(accepted(project)["review"]) == ["org__a-1"]
    before = trial_dirs(project)
    calls = docker_calls(project)
    # Stands in for a fixed gate: the no-op evidence now reads as the grader judged it.
    nop_dir = next((run_dir(project) / "trials" / "org__a-1").glob("nop-1-*"))
    status = {F2P[0]: "FAILED", P2P[0]: "PASSED"}
    (nop_dir / "verifier" / "status.json").write_text(json.dumps(status), encoding="utf-8", newline="\n")
    summary = run_accept(project, regrade=run_dir(project))
    assert "2 pass" in summary
    assert accepted(project)["pass"] == ["org__a-1", "org__b-2"]
    line = last_line(project, "org__a-1")
    assert line["regraded"] is True
    assert [t["name"] for t in line["trials"]] == ["gold-1", "gold-2", "gold-3", "gold-4", "nop-1", "offline-1"]
    assert trial_dirs(project) == before
    assert docker_calls(project) == calls


def test_regrade_keeps_outcomes(project: Path) -> None:
    """Regrade keeps outcomes (ACC-32): a drop stays `drop`, an undecided `undecided`, a task without a line none."""
    trial_scenarios(
        project,
        {"org__a-1": {"gold-1": {"reward": 0.0}}, "org__b-2": {"gold-1": {"exception": "VerifierTimeoutError"}}},
    )
    run_accept(project)
    write_task(project / "datasets" / LIVE / "tasks", "org__c-3")
    index = "".join(json.dumps({"id": t, "stratum": "ts"}) + "\n" for t in ("org__a-1", "org__b-2", "org__c-3"))
    (project / "datasets" / LIVE / "index.jsonl").write_text(index, encoding="utf-8", newline="\n")
    run_accept(project, regrade=run_dir(project))
    assert accepted(project)["drop"] == {"org__a-1": ["Gold fails (ACC-6)"]}
    assert list(accepted(project)["undecided"]) == ["org__b-2"]
    assert last_line(project, "org__b-2")["regraded"] is True
    assert "org__c-3" not in records(project)
    assert excluded(project) == {"org__a-1": "Gold fails (ACC-6)"}


def test_regrade_moved_run(project: Path) -> None:
    """Regrade moved run (ACC-32): the trial dirs are found in the run dir's new place."""
    trial_scenarios(project, {"org__a-1": {"nop-1": {"status": {F2P[0]: "PASSED", P2P[0]: "PASSED"}}}})
    run_accept(project)
    moved = project / "runs" / "archive" / run_dir(project).name
    moved.parent.mkdir()
    run_dir(project).rename(moved)
    run_accept(project, regrade=moved)
    result = json.loads((moved / "accepted.json").read_text(encoding="utf-8"))
    assert result["review"] == {"org__a-1": [f"Wrong labels (ACC-18): F2P passes without the fix: {F2P[0]}"]}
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


def test_dev_sanity(tmp_path: Path) -> None:
    """Dev-sanity (ACC-26): a dev-sanity task from Live is read with Live's facts."""
    write_task(tmp_path, "org__a-1")
    assert task_benchmark("dev-sanity", LIVE) == LIVE
    task = read_task(task_benchmark("dev-sanity", LIVE), tmp_path / "org__a-1")
    assert (task.repo_dir, task.repo, task.base_commit) == ("/testbed", "org/org__a-1", BASE)
    assert task.image == "registry.example/org__a-1"


def test_cli_needs_one_target(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """ACC-27: none or two of a benchmark, --resume and --regrade -> exit 1 with a message."""
    assert main(["accept"]) == 1
    assert "one of a benchmark, --resume <run-dir> or --regrade <run-dir>" in capsys.readouterr().err
    assert main(["accept", "--resume", "runs/x", "--regrade", "runs/x"]) == 1
    assert "one of a benchmark" in capsys.readouterr().err


def test_patch_lines(tmp_path: Path) -> None:
    """ACC-10–22, 28: a quoted path loses its quotes, a line keeps a form feed; a cut-off hunk fails the task."""
    quoted = 'diff --git "a/t/\\303\\274.js" "b/t/\\303\\274.js"\n--- "a/t/\\303\\274.js"\n+++ "b/t/\\303\\274.js"\n'
    patch = parse_patch(quoted + "@@ -1 +1 @@\n-x\n+a\x0cb\n")
    assert [(f.path, f.added, f.removed) for f in patch.files] == [("t/\\303\\274.js", ("a\x0cb",), ("x",))]
    write_task(tmp_path, "org__a-1")
    (tmp_path / "org__a-1" / "solution" / "solution.patch").write_text(
        GOLD_PATCH.replace("@@ -1 +1 @@", "@@ -1,3 +1,3 @@"), encoding="utf-8", newline="\n"
    )
    with pytest.raises(EvalHarnessError, match="task org__a-1"):
        read_task(LIVE, tmp_path / "org__a-1")


def write_reviewed(project: Path, reviewed: dict[str, str]) -> None:
    path = project / "datasets" / LIVE / "reviewed.json"
    path.write_text(json.dumps(reviewed), encoding="utf-8", newline="\n")


def test_reviewed(project: Path) -> None:
    """Reviewed (ACC-31): a listed task's review reasons no longer make it `review`; they are kept with the reason."""
    for task_id in ("org__a-1", "org__b-2"):
        instruction = project / "datasets" / LIVE / "tasks" / task_id / "instruction.md"
        instruction.write_text("Broken, see <img src=x>.", encoding="utf-8", newline="\n")
    write_reviewed(project, {"org__a-1": "the screenshot only repeats the text"})
    run_accept(project)
    assert accepted(project)["pass"] == ["org__a-1"]
    assert records(project)["org__a-1"]["reviewed"] == {
        "reason": "the screenshot only repeats the text",
        "reasons": ["Embedded media (ACC-11)"],
    }
    assert accepted(project)["review"] == {"org__b-2": ["Embedded media (ACC-11)"]}


def test_reviewed_drop(project: Path) -> None:
    """Reviewed drop (ACC-31): a listed task whose gold fails is still dropped."""
    write_reviewed(project, {"org__a-1": "kept"})
    trial_scenarios(project, {"org__a-1": {"gold-1": {"reward": 0.0}}})
    run_accept(project)
    assert accepted(project)["drop"] == {"org__a-1": ["Gold fails (ACC-6)"]}


def test_stale_review(project: Path) -> None:
    """Stale review (ACC-31): an id not in the index fails the run, naming it."""
    write_reviewed(project, {"org__gone-9": "kept"})
    with pytest.raises(EvalHarnessError, match="org__gone-9"):
        run_accept(project)
