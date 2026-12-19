"""Tests for `evalharness accept` (specs/07-acceptance.md), with a fake Harbor and Docker."""

import json
import sys
from pathlib import Path

import pytest

from evalharness import EvalHarnessError
from evalharness.acceptance.accept import accept
from evalharness.acceptance.facts import read_task, task_benchmark
from evalharness.acceptance.gates import (
    Probe,
    definition_reasons,
    duplicates,
    image_reasons,
    is_test_path,
    time_dependent_reasons,
)
from evalharness.acceptance.task import AcceptanceTask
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


def run_accept(project: Path, resume: Path | None = None, benchmark: str | None = LIVE) -> str:
    return accept(
        None if resume else benchmark,
        resume,
        2,
        project / "runs",
        project / "datasets",
        [sys.executable, str(FAKE_HARBOR)],
        [sys.executable, str(FAKE_DOCKER), str(project / "docker")],
        {"FAKE_HARBOR_SCENARIOS": str(project / "scenarios.json")},
    )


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


def live_task(**fields: object) -> AcceptanceTask:
    values: dict[str, object] = {
        "id": "t",
        "benchmark": LIVE,
        "dir": Path("t"),
        "repo_dir": "/testbed",
        "repo": "org/r",
        "base_commit": BASE,
        "image": "img",
        "f2p": tuple(F2P),
        "p2p": tuple(P2P),
        "gold_patch": GOLD_PATCH,
        "test_patch": TEST_PATCH,
        "instruction": "Fix the bug.",
        "verifier_timeout_sec": 3000.0,
        "verifier_offline": False,
    }
    return AcceptanceTask(**(values | fields))  # pyright: ignore[reportArgumentType]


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


def test_duration_in_an_id() -> None:
    """Duration in an id (ACC-8): `(102ms)` in no source -> flagged; `500ms` in the test patch -> not."""
    task = live_task(
        p2p=("suite > writes a file (102ms)", "suite > retries after 500ms", "log 2026-12-18 10:00 x"),
        test_patch=TEST_PATCH + "+it('retries after 500ms', () => {});\n",
    )
    assert time_dependent_reasons(task, found=("2026-12-18 10:00",)) == [
        "Time-dependent id (ACC-8): suite > writes a file (102ms)"
    ]


def test_shipped_changes() -> None:
    """Shipped changes (ACC-24), named branch (ACC-25), image facts (ACC-5) from the probe."""
    probe = Probe(head=BASE, status=(" M test/a.test.js",), branches=("master",), glibc="musl", found=())
    reasons = image_reasons(live_task(instruction="Create a branch from main and fix it."), probe)
    assert reasons == [
        "Bad image (ACC-5): not glibc (musl)",
        "Shipped changes (ACC-24): M test/a.test.js",
        "Missing branch (ACC-25): main not in the image",
    ]


def test_shipped_lockfiles() -> None:
    """Shipped changes (ACC-24): changed lockfiles alone are not flagged."""
    probe = Probe(
        head=BASE, status=(" M package-lock.json", " M packages/x/yarn.lock"), branches=(), glibc="glibc 2.36", found=()
    )
    assert image_reasons(live_task(), probe) == []


def test_static_flags() -> None:
    """Static flags (ACC-10–13, 19–22): each gate's pattern is flagged; the plain task is not."""
    assert definition_reasons(live_task()) == []
    assert definition_reasons(live_task(instruction="Repro: https://stackblitz.com/edit/x")) == []  # ACC-11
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
@@ -0,0 +1,3 @@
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
    task = live_task(
        gold_patch=gold,
        test_patch=test,
        f2p=("No Unused Things > reports",),
        instruction="It breaks: https://github.com/user-attachments/assets/1a2b\nhttps://stackblitz.com/edit/x\n"
        + "+export function parseVersion(text: string) {}\n",
    )
    assert definition_reasons(task) == [  # the instruction names parseVersion, so nothing is hidden
        "Embedded media (ACC-11)",
        "Solution in the instruction (ACC-12)",
        "Patch scope (ACC-13): test patch changes src/setup.js",
        "New tests not graded (ACC-19)",
        "Ids defined by the fix (ACC-20): No Unused Things",
        "Snapshots (ACC-21): test/__snapshots__/a.snap",
        "Dependency change (ACC-22)",
    ]
    graded = ("version.test.ts > parses versions",)
    hidden = live_task(gold_patch=gold, test_patch=test, f2p=graded, instruction="Fix it.")
    assert "Hidden interface (ACC-10): parseVersion, src/version.ts" in definition_reasons(hidden)
    ungraded = live_task(gold_patch=gold, test_patch=test, instruction="Fix it.")  # its F2P test is in another file
    assert not any("ACC-10" in r for r in definition_reasons(ungraded))


def test_embedded_media_in_code() -> None:
    """ACC-11: an image only inside Markdown code is text, not flagged; outside it is flagged."""
    code = "Remove embeds (`![alt](x.png)`).\n\n```jsx\n<img src={a} />\n```\n"
    assert definition_reasons(live_task(instruction=code)) == []
    assert definition_reasons(live_task(instruction=code + "See ![shot](x.png).")) == ["Embedded media (ACC-11)"]


def test_new_test_graded_by_decoded_or_suite_title() -> None:
    """ACC-19: a title is matched decoded and trimmed; a new suite's title matches a suite-level id."""

    def test_patch(lines: str) -> str:
        return f"diff --git a/a.test.js b/a.test.js\n--- a/a.test.js\n+++ b/a.test.js\n@@ -1 +1,3 @@\n{lines}"

    escaped = test_patch("+test('\\nignores the h\\'X\\' tag', () => {\n")
    graded = ("a.test.js > ignores the h'X' tag",)
    assert definition_reasons(live_task(test_patch=escaped, f2p=graded)) == []
    suite = test_patch("+  test.describe('with layout', () => {\n+    test('single node layout', () => {\n")
    assert definition_reasons(live_task(test_patch=suite, f2p=("a.test.js::with layout [chromium]",))) == []
    ungraded = live_task(test_patch=suite, f2p=("a.test.js::other suite [chromium]",))
    assert definition_reasons(ungraded) == ["New tests not graded (ACC-19)"]


def test_hidden_interface_in_prose() -> None:
    """Hidden interface in prose (ACC-10): a name only in a comment or test title, a file in a named new package."""
    gold = """diff --git a/src/marker.ts b/src/marker.ts
--- a/src/marker.ts
+++ b/src/marker.ts
@@ -1 +1,2 @@
+export class MarkerTag {}
diff --git a/packages/group/alpha/lib/helper.js b/packages/group/alpha/lib/helper.js
new file mode 100644
--- /dev/null
+++ b/packages/group/alpha/lib/helper.js
@@ -0,0 +1 @@
+module.exports = Helper;
"""
    test = """diff --git a/test/marker.test.ts b/test/marker.test.ts
--- /dev/null
+++ b/test/marker.test.ts
@@ -0,0 +1,4 @@
+// MarkerTag marks the item
+it("only MarkerTag marks it", () => isMarked(mark()));
+var Helper = require( './../lib/helper.js' );
"""
    graded = ("only MarkerTag marks it",)
    task = live_task(gold_patch=gold, test_patch=test, f2p=graded, instruction="Add the package `Group/Alpha`.")
    assert definition_reasons(task) == []
    other_package = live_task(gold_patch=gold, test_patch=test, f2p=graded, instruction="Add the package `group/beta`.")
    assert definition_reasons(other_package) == ["Hidden interface (ACC-10): packages/group/alpha/lib/helper.js"]


def test_own_version() -> None:
    """Own version (ACC-22): a new package.json whose only version line is its own version is not flagged."""
    gold = """diff --git a/packages/alpha/package.json b/packages/alpha/package.json
new file mode 100644
--- /dev/null
+++ b/packages/alpha/package.json
@@ -0,0 +1,4 @@
+{
+  "name": "alpha",
+  "version": "0.0.0"
+}
"""
    assert definition_reasons(live_task(gold_patch=gold)) == []


def test_definition_flags_only(project: Path) -> None:
    """Definition flags only (ACC-3, 11, 14): flagged, every trial gate passes -> `review`, never `drop`."""
    (project / "datasets" / LIVE / "tasks" / "org__a-1" / "instruction.md").write_text(
        "Broken, see <img src=x>.", encoding="utf-8", newline="\n"
    )
    run_accept(project)
    assert accepted(project)["review"] == {"org__a-1": ["Embedded media (ACC-11)"]}
    assert excluded(project) == {}


def test_duplicates() -> None:
    """ACC-14: the same repo, base commit and F2P set -> both flagged, each naming the other."""
    tasks = [live_task(id="t1"), live_task(id="t2"), live_task(id="t3", f2p=("other",))]
    tasks.append(live_task(id="t4", base_commit="b" * 40))  # a later fix graded by the same test
    assert duplicates(tasks) == {"t1": ["t2"], "t2": ["t1"]}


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
    """Healthcheck (ACC-30, 5): every try ends in HealthcheckError -> `review`."""
    trial_scenarios(project, {"org__a-1": {"gold-1": {"exception": "HealthcheckError", "reward": None}}})
    run_accept(project)
    assert accepted(project)["review"] == {"org__a-1": ["Bad image (ACC-5): healthcheck failed in every try of gold-1"]}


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


def test_dev_sanity(tmp_path: Path) -> None:
    """Dev-sanity (ACC-26): a dev-sanity task from Live is read with Live's facts."""
    write_task(tmp_path, "org__a-1")
    assert task_benchmark("dev-sanity", LIVE) == LIVE
    task = read_task(task_benchmark("dev-sanity", LIVE), tmp_path / "org__a-1")
    assert (task.repo_dir, task.repo, task.base_commit) == ("/testbed", "org/org__a-1", BASE)
    assert task.image == "registry.example/org__a-1"


def test_cli_needs_one_target(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """ACC-27: neither a benchmark nor --resume -> exit 1 with a message."""
    assert main(["accept"]) == 1
    assert "either a benchmark or --resume" in capsys.readouterr().err


def test_test_paths() -> None:
    """ACC-13: test folders, test file names and test runner configs are test paths; other files are not."""
    tests = ["lib/__tests/a.js", "src/a.test.ts", "test.sh", "ts/test.tsconfig.json", "vitest.new.config.ts"]
    tests += ["packages/x/jest.config.js", "karma.conf.js", ".mocharc.yml", "a/__snapshots__/b.snap"]
    assert all(is_test_path(p) for p in tests)
    assert not any(is_test_path(p) for p in ["vite.config.ts", "scripts/build-tests.mjs", "src/testing.ts"])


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
