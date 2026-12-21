"""Stands in for `harbor lint --json <dirs>` and `harbor trials start -c <config>` with the oracle agent, writing
what Harbor writes for an acceptance trial (SWE-bench-Live tasks), per a scenario.

Called as `fake_harbor_accept.py <scenario-file> <harbor args>`. The scenario file: `{"lint": {task: [rule]}, "trials": {task: {"<kind>-<n>": try or
[try per try]}}}`. Try keys: reward (null: none), exception, oracle (agent/oracle.txt text). Defaults: gold reward
1.0, no-op 0.0 printing the task's base as HEAD.
"""

import json
import sys
import tomllib
from pathlib import Path

import yaml


def main() -> None:
    scenarios = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if sys.argv[2] == "lint":
        lint(scenarios.get("lint", {}), [Path(d) for d in sys.argv[4:]])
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
    if kind == "nop":
        (trial_dir / "agent" / "oracle.txt").write_text(scenario.get("oracle", oracle(task_dir)), encoding="utf-8")
    reward = scenario.get("reward", 0.0 if kind == "nop" else 1.0)
    result: dict[str, object] = {
        "trial_name": config["trial_name"],
        "verifier_result": {"rewards": {"reward": reward}} if reward is not None else None,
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


def oracle(task_dir: Path) -> str:
    base = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))["metadata"]["base_commit"]
    return f"acceptance-head: {base}\n"


if __name__ == "__main__":
    main()
