"""Run SWE-bench-Live verifiers on the gold patch outside Harbor, one task at a time, with phase timings."""

import argparse
import json
import re
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path

from evalharness.benchmarks.swe_bench_live_multilang import adapter, grade

REPO = Path(__file__).resolve().parent.parent
# Docker command as a parameter so it can be substituted, per AGENTS.md
DOCKER = ["docker"]
# Upstream's grading resources (SBL-8).
CPUS = "4"
MEMORY = "16g"
# Echoed between the lines of run_tests.sh (rebuild, test, print), so each phase can be timed. Searched anywhere in
# a line: under a terminal, a progress spinner's escape codes can precede it.
MARKER = "@@phase"
PHASE = re.compile(r"@@phase (\S+) (\d+)")
EXIT = re.compile(r"@@exit (\d+)")
# How the verifier's commands run. plain is tests/test.sh's way (SBL-7). tty gives them a terminal, as upstream's
# interactive shell had. twice runs them twice, so the second run can replay a tool's cache (e.g. nx).
MODES = {
    "plain": "bash -i /out/phases.sh",
    "tty": 'script -qec "bash -i /out/phases.sh" /dev/null',
    "twice": "bash -i /out/phases.sh; bash -i /out/phases.sh",
}
# Applies the patches as tests/test.sh does, runs the commands within the time limit, then grade.py.
CONTAINER_SCRIPT = """mkdir -p /logs/verifier; cd /testbed
git apply --reject --whitespace=nowarn /tests/test.patch
git apply --reject --whitespace=nowarn /solution/solution.patch
timeout {timeout} {command}
echo "@@exit $?"
python3 /tests/grade.py
cp /logs/verifier/* /out/
"""


def log(message: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}", flush=True)


def phases_script(run_tests: str) -> str:
    """run_tests.sh with a timestamp marker before each line and after the last."""
    lines = []
    for number, line in enumerate(run_tests.splitlines(), start=1):
        lines.append(f'echo "{MARKER} {number} $(date +%s)"')
        lines.append(line)
    lines.append(f'echo "{MARKER} end $(date +%s)"')
    return "\n".join(lines) + "\n"


def phase_seconds(stdout: str) -> dict[str, int]:
    """Seconds per run_tests.sh line (1 rebuild, 2 test, 3 print); the last run counts when there were two."""
    marks: dict[str, int] = {}
    for match in PHASE.finditer(stdout):
        marks[match.group(1)] = int(match.group(2))
    names = ["1", "2", "3", "end"]
    seconds = {}
    for name, following in zip(names, names[1:]):
        if name in marks and following in marks:
            seconds[name] = marks[following] - marks[name]
    return seconds


def bad_tests(statuses: dict[str, str], tests: tuple[str, ...], must_pass: bool) -> dict[str, int]:
    """Expected tests without a result, or failed (or, for F2P, not passed), as grade.is_resolved judges them."""
    missing = 0
    failed = 0
    for case in tests:
        key = grade.resolve_test_case(case, statuses)
        if key is None:
            missing += 1
        elif "fail" in statuses[key].lower() or (must_pass and "pass" not in statuses[key].lower()):
            failed += 1
    return {"missing": missing, "failed": failed, "of": len(tests)}


def docker_ok(docker: list[str], args: list[str]) -> str:
    result = subprocess.run([*docker, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return result.stdout.strip() if result.returncode == 0 else ""


def check_task(docker: list[str], row: adapter.Row, mode: str, timeout: int, out_dir: Path) -> dict[str, object]:
    task_dir = out_dir / "tasks" / row.instance_id
    adapter.write_task(row, task_dir)  # SBL-5, so the image is the one Harbor builds (history stripped, SBL-10)
    work = out_dir / row.instance_id
    work.mkdir()
    (work / "phases.sh").write_text(phases_script(row.run_tests_sh), encoding="utf-8", newline="\n")
    record: dict[str, object] = {"task": row.instance_id, "mode": mode, "timeout_sec": timeout}
    started = time.monotonic()
    image = docker_ok(docker, ["build", "-q", str(task_dir / "environment")])
    record["build_sec"] = round(time.monotonic() - started)
    if not image:
        record["error"] = "docker build failed"
        return record
    command = [
        *docker,
        "run",
        "--rm",
        "--cpus",
        CPUS,
        "--memory",
        MEMORY,
        "--mount",
        f"type=bind,source={task_dir / 'tests'},target=/tests,readonly",
        "--mount",
        f"type=bind,source={task_dir / 'solution'},target=/solution,readonly",
        "--mount",
        f"type=bind,source={work},target=/out",
        "--entrypoint",
        "bash",
        image,
        "-c",
        CONTAINER_SCRIPT.format(timeout=timeout, command=MODES[mode]),
    ]
    started = time.monotonic()
    with (work / "stdout.txt").open("w", encoding="utf-8", newline="\n") as stdout:
        subprocess.run(command, stdout=stdout, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
    record["verifier_sec"] = round(time.monotonic() - started)
    output = (work / "stdout.txt").read_text(encoding="utf-8", errors="replace")
    record["phase_sec"] = phase_seconds(output)
    exits = EXIT.findall(output)
    record["timed_out"] = bool(exits) and exits[-1] == "124"
    reward_file = work / "reward.txt"
    record["reward"] = float(reward_file.read_text(encoding="utf-8").strip()) if reward_file.exists() else None
    status_file = work / "status.json"
    if status_file.exists():
        statuses = json.loads(status_file.read_text(encoding="utf-8"))
        record["results"] = len(statuses)
        record["f2p"] = bad_tests(statuses, row.fail_to_pass, must_pass=True)
        record["p2p"] = bad_tests(statuses, row.pass_to_pass, must_pass=False)
    docker_ok(docker, ["image", "rm", image])
    docker_ok(docker, ["image", "rm", row.docker_image])
    return record


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Gold-patch verifier runs of SWE-bench-Live tasks (kept or dropped), one at a time, as "
        "tests/test.sh grades them, without Harbor. Writes runs/live-verifier-<mode>-<time>/results.jsonl, one line "
        "per task: phase seconds, timeout, reward, missing or failed F2P and P2P tests. Run it while nothing else "
        "uses Docker heavily: contention is what it rules out."
    )
    parser.add_argument("tasks", nargs="+", help="instance ids")
    parser.add_argument("--mode", choices=sorted(MODES), default="plain")
    parser.add_argument(
        "--timeout",
        type=int,
        default=9000,
        help="seconds for the commands (upstream: 150 h per command, in effect none)",
    )
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="evalharness-upstream-") as upstream_dir:
        files = adapter.fetch(Path(upstream_dir), adapter.BASE_URL)
        rows = {row.instance_id: row for split in adapter.SPLITS for row in adapter.read_rows(split, files[split])}
    unknown = [t for t in args.tasks if t not in rows]
    if unknown:
        raise SystemExit(f"not in SWE-bench-Live MultiLang: {', '.join(unknown)}")
    out_dir = REPO / "runs" / f"live-verifier-{args.mode}-{datetime.now():%Y%m%d-%H%M%S}"
    out_dir.mkdir(parents=True)
    log(f"{len(args.tasks)} tasks, mode {args.mode}, output in {out_dir}")
    for number, task_id in enumerate(args.tasks, start=1):
        log(f"[{number}/{len(args.tasks)}] {task_id} start")
        record = check_task(DOCKER, rows[task_id], args.mode, args.timeout, out_dir)
        with (out_dir / "results.jsonl").open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(record) + "\n")
        log(f"[{number}/{len(args.tasks)}] {task_id}: {json.dumps(record)}")
    log("done")


if __name__ == "__main__":
    main()
