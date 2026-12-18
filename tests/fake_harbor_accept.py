"""Stands in for `harbor lint --json <dirs>` and `harbor trials start -c <config>` with the oracle agent, writing
what Harbor writes for an acceptance trial (SWE-bench-Live tasks), per a scenario.

The scenario file (env FAKE_HARBOR_SCENARIOS): `{"lint": {task: [rule]}, "trials": {task: {"<kind>-<n>": try or
[try per try]}}}`. Try keys: reward (null: none), exception, verifier_seconds, probe (agent/oracle.txt text),
status (status.json). Defaults: gold and offline reward 1.0, no-op 0.0 with a probe matching the task and every
F2P test failing, every P2P test passing.
"""

import json
import os
import sys
import tomllib
from pathlib import Path

import yaml


def main() -> None:
    scenarios = json.loads(Path(os.environ["FAKE_HARBOR_SCENARIOS"]).read_text(encoding="utf-8"))
    if sys.argv[1] == "lint":
        lint(scenarios.get("lint", {}), [Path(d) for d in sys.argv[3:]])
        return
    config = yaml.safe_load(Path(sys.argv[sys.argv.index("-c") + 1]).read_text(encoding="utf-8"))
    trials_dir = Path(config["trials_dir"])
    trial_dir = trials_dir / config["trial_name"]
    task_dir = Path(config["task"]["path"])
    name = "-".join(config["trial_name"].split("-")[:2])  # e.g. gold-1
    try_number = sum(1 for d in trials_dir.iterdir() if d.name.startswith(f"{name}-"))
    scenario = scenarios.get("trials", {}).get(trials_dir.name, {}).get(name, {})
    if isinstance(scenario, list):
        scenario = scenario[try_number - 1]
    kind = name.split("-")[0]
    (trial_dir / "agent").mkdir(parents=True, exist_ok=True)
    (trial_dir / "verifier").mkdir(exist_ok=True)
    if kind == "nop":
        (trial_dir / "agent" / "oracle.txt").write_text(scenario.get("probe", probe(task_dir)), encoding="utf-8")
        status = scenario.get("status", default_status(task_dir))
        (trial_dir / "verifier" / "status.json").write_text(json.dumps(status), encoding="utf-8")
    reward = scenario.get("reward", 0.0 if kind == "nop" else 1.0)
    seconds = scenario.get("verifier_seconds", 60)
    result: dict[str, object] = {
        "trial_name": config["trial_name"],
        "verifier_result": {"rewards": {"reward": reward}} if reward is not None else None,
        "verifier": {"started_at": "2026-12-18T10:00:00Z", "finished_at": f"2026-12-18T10:{seconds // 60:02d}:00Z"},
    }
    if scenario.get("exception"):
        result["exception_info"] = {"exception_type": scenario["exception"], "exception_message": "fake"}
    (trial_dir / "result.json").write_text(json.dumps(result), encoding="utf-8")


def lint(findings: dict[str, list[str]], task_dirs: list[Path]) -> None:
    items = []
    for task_dir in task_dirs:
        for rule in findings.get(task_dir.name, []):
            items.append({"path": str(task_dir / "task.toml"), "rule": rule, "message": "fake finding"})
    print(json.dumps(items))


def probe(task_dir: Path) -> str:
    base = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))["metadata"]["base_commit"]
    return f"acceptance-head: {base}\nacceptance-branch: main\nacceptance-glibc: glibc 2.36\n"


def default_status(task_dir: Path) -> dict[str, str]:
    config = json.loads((task_dir / "tests" / "config.json").read_text(encoding="utf-8"))
    return {t: "FAILED" for t in config["FAIL_TO_PASS"]} | {t: "PASSED" for t in config["PASS_TO_PASS"]}


if __name__ == "__main__":
    main()
