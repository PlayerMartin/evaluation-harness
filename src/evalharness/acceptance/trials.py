"""Acceptance's Harbor and Docker calls: lint, oracle trials, image pulls and cleanup, task copies (ACC-28, 29)."""

import json
import secrets
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import tomlkit
import yaml

from evalharness import EvalHarnessError
from evalharness.acceptance.gates import all_time_texts
from evalharness.acceptance.task import AcceptanceTask

TRIES = 3  # ACC-30
LINT_BATCH = 100  # task dirs per `harbor lint`
NOP_FILE = "acceptance-nop"  # ACC-7
TEXTS_FILE = "acceptance-texts.txt"  # ACC-7, ACC-8
# ACC-7: the probe, as prefixed lines on stdout (Harbor's agent/oracle.txt), then the one-file change.
NOP_SOLVE = """#!/bin/bash
cd {repo_dir}
g() {{ git -c safe.directory='*' "$@"; }}
echo "acceptance-head: $(g rev-parse HEAD)"
g status --porcelain --untracked-files=no | sed 's/^/acceptance-status: /'
g for-each-ref --format='%(refname:short)' refs/heads | sed 's/^/acceptance-branch: /'
echo "acceptance-glibc: $(getconf GNU_LIBC_VERSION 2>&1 | head -1)"
while IFS= read -r text; do
  if [ -n "$text" ] && g grep -q -F -e "$text"; then echo "acceptance-found: $text"; fi
done < /solution/{texts_file}
touch {nop_file}
"""


@dataclass(frozen=True)
class Trial:
    """One trial's result after its tries (ACC-30): `outcome` is `reward`, `verifier timeout`, `healthcheck` or
    `infrastructure`."""

    outcome: str
    reward: float | None
    error: str
    dir: Path
    verifier_seconds: float | None


def harbor_env(environ: dict[str, str]) -> dict[str, str]:
    # Harbor reads task files without an encoding; on Windows only UTF-8 mode reads them right (facts/harbor.md).
    return {**environ, "PYTHONUTF8": "1"}


def lint(harbor: list[str], task_dirs: list[Path], environ: dict[str, str]) -> dict[str, list[str]]:
    """ACC-4: findings per task id; tasks without findings are absent."""
    findings: dict[str, list[str]] = {}
    for start in range(0, len(task_dirs), LINT_BATCH):
        batch = [d.resolve() for d in task_dirs[start : start + LINT_BATCH]]
        result = subprocess.run(
            [*harbor, "lint", "--json", *[str(d) for d in batch]],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=harbor_env(environ),
            check=False,
        )
        try:
            items = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise EvalHarnessError(f"harbor lint failed: {result.stdout}{result.stderr}") from exc
        for item in items:
            path = Path(item["path"]).resolve()
            task_dir = next(d for d in batch if path == d or d in path.parents)  # a finding names a file in it
            findings.setdefault(task_dir.name, []).append(f"{item['rule']}: {item['message']}")
    return findings


def pull(docker: list[str], image: str) -> str | None:
    """ACC-5: None once pulled, else the last try's error."""
    error = ""
    for _ in range(TRIES):
        result = subprocess.run(
            [*docker, "pull", image], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
        )
        if result.returncode == 0:
            return None
        error = (result.stderr or result.stdout).strip()[-300:]
    return error


def remove_images(docker: list[str], image: str) -> None:
    """ACC-28: task images are GBs each; Harbor removes the images it built, not the pulled ones or the cache."""
    for command in (["image", "rm", "--force", image], ["builder", "prune", "--force"]):
        subprocess.run([*docker, *command], capture_output=True, check=False)


def nop_copy(task: AcceptanceTask, out: Path) -> Path:
    """ACC-7: the task with a solve.sh that prints the probe and adds one empty file."""
    copy = fresh_copy(task, out)
    shutil.rmtree(copy / "solution")
    (copy / "solution").mkdir()
    solve = NOP_SOLVE.format(repo_dir=task.repo_dir, texts_file=TEXTS_FILE, nop_file=NOP_FILE)
    (copy / "solution" / "solve.sh").write_text(solve, encoding="utf-8", newline="\n")
    texts = "".join(text + "\n" for text in all_time_texts(task))
    (copy / "solution" / TEXTS_FILE).write_text(texts, encoding="utf-8", newline="\n")
    return copy


def offline_copy(task: AcceptanceTask, out: Path) -> Path:
    """ACC-6: the task with its verifier offline."""
    copy = fresh_copy(task, out)
    doc = tomlkit.parse((copy / "task.toml").read_text(encoding="utf-8"))
    doc["verifier"]["network_mode"] = "no-network"  # pyright: ignore[reportIndexIssue]
    (copy / "task.toml").write_text(tomlkit.dumps(doc), encoding="utf-8", newline="\n")
    return copy


def fresh_copy(task: AcceptanceTask, out: Path) -> Path:
    if out.exists():  # a resumed run copies again
        shutil.rmtree(out)
    shutil.copytree(task.dir, out)
    return out


def run_trial(harbor: list[str], task_dir: Path, trials_dir: Path, name: str, environ: dict[str, str]) -> Trial:
    """ACC-29, ACC-30: up to 3 tries of the oracle; a reward or a verifier timeout ends it."""
    trial = Trial("infrastructure", None, "", trials_dir, None)
    for _ in range(TRIES):
        trial = run_try(harbor, task_dir, trials_dir / f"{name}-{secrets.token_hex(4)}", environ)
        if trial.outcome in ("reward", "verifier timeout"):
            return trial
    return trial


def run_try(harbor: list[str], task_dir: Path, trial_dir: Path, environ: dict[str, str]) -> Trial:
    trial_dir.mkdir(parents=True)
    # The trial name names the Docker Compose projects, so it must be unique (the token) and lowercase.
    config = {
        "trial_name": trial_dir.name,
        "trials_dir": str(trial_dir.parent.resolve()),
        "task": {"path": str(task_dir.resolve())},
        "agent": {"name": "oracle"},
        "environment": {"type": "docker", "delete": True},
    }
    config_path = trial_dir / "harbor-config.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8", newline="\n")
    with (trial_dir / "harbor.log").open("w", encoding="utf-8", newline="\n") as log:
        command = [*harbor, "trials", "start", "-c", str(config_path)]
        subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=harbor_env(environ),
            check=False,
        )
    result_path = trial_dir / "result.json"
    if not result_path.is_file():
        return Trial("infrastructure", None, "no result.json (see harbor.log)", trial_dir, None)
    return classify(json.loads(result_path.read_text(encoding="utf-8")), trial_dir)


def classify(result: dict[str, object], trial_dir: Path) -> Trial:
    """ACC-30: Harbor's result.json -> the trial's outcome."""
    exception = result.get("exception_info") or {}
    error = str(exception.get("exception_type", "")) if isinstance(exception, dict) else ""
    verifier_result = result.get("verifier_result") or {}
    rewards = verifier_result.get("rewards") if isinstance(verifier_result, dict) else None
    reward = rewards.get("reward") if isinstance(rewards, dict) else None
    seconds = phase_seconds(result.get("verifier"))
    if error == "VerifierTimeoutError":
        return Trial("verifier timeout", None, error, trial_dir, seconds)
    if error == "HealthcheckError":
        return Trial("healthcheck", None, error, trial_dir, seconds)
    if error or reward is None:
        return Trial("infrastructure", None, error or "no reward", trial_dir, seconds)
    return Trial("reward", float(reward), "", trial_dir, seconds)


def phase_seconds(phase: object) -> float | None:
    """ACC-9: a phase's duration from its `started_at`/`finished_at`."""
    if not isinstance(phase, dict) or not phase.get("started_at") or not phase.get("finished_at"):
        return None
    started = datetime.fromisoformat(str(phase["started_at"]).replace("Z", "+00:00"))
    finished = datetime.fromisoformat(str(phase["finished_at"]).replace("Z", "+00:00"))
    return (finished - started).total_seconds()
