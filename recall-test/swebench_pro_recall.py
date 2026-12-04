#!/usr/bin/env python3
"""File-recognition test on SWE-bench Pro V2.

For each task the model gets only the repository name and the task description (no code) and has to name the
files the fix modifies. The answer is graded against the files the gold patch touches:

    grade = |predicted ∩ gold| / |gold|        (1.0 = full recognition)

Test files (tests, test data, fixtures, test helpers) are left out: the model is told not to list them, they are
removed from the gold files, and any the model lists anyway do not count against precision. Tasks whose description
already names a gold-patch file are skipped, since there the answer is in the prompt, and so are tasks whose gold
patch touches only test files.
By default the description is the issue text (problem_statement); --fields adds the requirements and new-interface
sections, which name files often enough that over half the tasks are then skipped.

Data: HuggingFace ScaleAI/SWE-bench_Pro, config "default" (= the 642 tasks under v2/tasks in
github.com/scaleapi/SWE-bench_Pro-os; the HF copy is the same data with normalised columns).

Model and endpoint match agents/glm-flash-high.yaml: glm-5.3-flash on e-infra (cerit), thinking "high", which Pi
sends as reasoning_effort=high plus thinking_token_budget=16384, with max_tokens=64000.

Stdlib only. Usage:

    python recall-test/swebench_pro_recall.py                    # all tasks, results in recall-test/results/
    python recall-test/swebench_pro_recall.py --limit 20         # first 20 tasks
    python recall-test/swebench_pro_recall.py --hard             # HARD-51 subset
    python recall-test/swebench_pro_recall.py --fields problem_statement,requirements,interface

Re-running with the same --out continues where it stopped: tasks already in the results file are not asked again.

Transcripts: every request is saved whole (prompt, request parameters, each attempt, the raw response with the
model's thinking, the grading) as <out>.transcripts/<instance_id>__<UTC time>.json; the results record names it.

Monitoring: progress goes to stderr and, with full detail (retries, answers that could not be parsed, thinking-budget
hits), to <out>.log; follow a live run with `tail -f recall-test/results/<name>.log`. A heartbeat line every
--heartbeat seconds lists the requests still in flight and how long each has been waiting.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
log = logging.getLogger("recall")

# --- agents/glm-flash-high.yaml + endpoints/cerit.yaml ---------------------------------------------------------
BASE_URL = "https://llm.ai.e-infra.cz/v1"
API_KEY_ENV = "E_INFRA_API_TOKEN"
MODEL = "deepseek-v4.1-flash"  # "deepseek-v4.1-flash" "glm-5.3-flash"
MAX_TOKENS = 64000
REASONING_EFFORT = "high"
THINKING_BUDGET = 16384  # Pi's budget for "high"; vLLM honours it as thinking_token_budget
MAX_CONCURRENCY = 3  # the key allows 3 parallel requests, shared with harness runs

# --- dataset ----------------------------------------------------------------------------------------------------
HF_DATASET = "ScaleAI/SWE-bench_Pro"
HF_ROWS_URL = "https://datasets-server.huggingface.co/rows"
HF_PAGE = 100
FIELDS = ("problem_statement", "requirements", "interface")
DEFAULT_FIELDS = ("problem_statement",)  # the issue text; requirements/interface often name the files (353 of 642 leak)
FIELD_TITLES = {"problem_statement": None, "requirements": "Requirements", "interface": "New Interfaces"}

# Test code, test data and test helpers: left out of the gold files, and of precision if the model lists them anyway.
TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|testdata|test_data|testenv|testing|fixtures?|__fixtures__|__mocks__|__snapshots__|spec|e2e)/"
    r"|(^|/)(test_[^/]*\.py|[^/]*_test\.py|conftest\.py|[^/]*_test\.go|[^/]*[.\-](test|spec)\.[cm]?[jt]sx?)$"
)
SYSTEM_PROMPT = (
    "You will be given a repository name and a task description. You do NOT have access to the code. From your knowledge of the "
    "repository, name every file that has to be modified (or created) to implement the task. Do not include test "
    "files (tests, test data, fixtures, test helpers).\n\n"
    "Answer with only a JSON object of this form and nothing else:\n"
    '{"files": ["path/relative/to/repo/root.ext", "..."]}'
)


# --- data -------------------------------------------------------------------------------------------------------
def http_json(url: str, body: dict | None = None, headers: dict | None = None, timeout: float = 120) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json", "User-Agent": "swebench-pro-recall", **(headers or {})},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def load_tasks(config: str, cache: Path) -> list[dict]:
    """All rows of one HF config, cached as JSON next to the results."""
    if cache.is_file():
        log.info("dataset: %s (cached)", cache)
        return json.loads(cache.read_text(encoding="utf-8"))
    log.info("dataset: downloading %s config %r from HuggingFace", HF_DATASET, config)
    rows, offset, total = [], 0, None
    while total is None or offset < total:
        query = urllib.parse.urlencode(
            {"dataset": HF_DATASET, "config": config, "split": "test", "offset": offset, "length": HF_PAGE}
        )
        for attempt in range(5):
            try:
                page = http_json(f"{HF_ROWS_URL}?{query}")
                break
            except (urllib.error.URLError, OSError, ValueError) as exc:
                if attempt == 4:
                    raise
                log.warning("dataset page at offset %d: %s; retrying", offset, exc)
                time.sleep(3 * (attempt + 1))
        total = page["num_rows_total"]
        rows += [r["row"] for r in page["rows"]]
        offset += HF_PAGE
        log.debug("dataset: %d/%d rows", len(rows), total)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(rows), encoding="utf-8")
    return rows


def description(task: dict, fields: tuple[str, ...]) -> str:
    parts = []
    for field in fields:
        text = (task.get(field) or "").strip()
        if not text:
            continue
        title = FIELD_TITLES.get(field)
        parts.append(f"## {title}\n{text}" if title else text)
    return "\n\n".join(parts)


_DIFF_HEADER = re.compile(r"^diff --git a/(\S+) b/(\S+)$", re.MULTILINE)


PROMPT_SHA = hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()[:12]  # results from another prompt are asked again


def is_test_path(path: str) -> bool:
    return TEST_PATH.search(path) is not None


def gold_files(patch: str) -> list[str]:
    """Files the gold patch touches (modified, added, deleted; both sides of a rename), test files included."""
    files: list[str] = []
    for a, b in _DIFF_HEADER.findall(patch):
        for path in (a, b):
            if path not in files:
                files.append(path)
    return files


def mentioned(path: str, text: str) -> bool:
    """True if the text names the path, or a tail of it with at least one directory (`posts/cache.js`).

    A prefix is allowed (`/app/src/x.js`, `navidrome/server/server.go`, `go.flipt.io/.../client.go`); a longer
    name is not (`otherposts/cache.js`, `cache.json`).
    """
    parts = path.split("/")
    tails = ["/".join(parts[i:]) for i in range(len(parts) - 1)] or [path]
    return any(re.search(rf"(?<![\w\-]){re.escape(tail)}(?![\w\-/])", text) for tail in tails)


# --- model ------------------------------------------------------------------------------------------------------
def api_key() -> str:
    key = os.environ.get(API_KEY_ENV)
    if key:
        return key
    for env_file in (HERE / ".env", HERE.parent / ".env", Path.cwd() / ".env"):
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                name, sep, value = line.strip().removeprefix("export ").partition("=")
                if sep and name.strip() == API_KEY_ENV:
                    return value.strip().strip("'\"")
    sys.exit(f"{API_KEY_ENV} is not set (environment or .env)")


def request_body(repo: str, text: str) -> dict:
    return {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Repository: {repo}\n\n<task_description>\n{text}\n</task_description>"},
        ],
        "max_tokens": MAX_TOKENS,
        "reasoning_effort": REASONING_EFFORT,
        "thinking_token_budget": THINKING_BUDGET,
    }


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def ask(key: str, body: dict, label: str, attempts: list[dict], retries: int = 6) -> dict:
    """POST the request, retrying transient failures; every attempt is appended to `attempts`."""
    for attempt in range(retries):
        sent = time.monotonic()
        entry = {"attempt": attempt + 1, "sent_at": now_iso()}
        attempts.append(entry)
        log.debug("%s: request sent (attempt %d/%d)", label, attempt + 1, retries)
        try:
            reply = http_json(f"{BASE_URL}/chat/completions", body, {"Authorization": f"Bearer {key}"}, timeout=1800)
            entry.update(seconds=round(time.monotonic() - sent, 1), outcome="ok")
            return reply
        except urllib.error.HTTPError as exc:
            detail = " ".join(exc.read().decode(errors="replace").split())[:300]
            problem = f"HTTP {exc.code}: {detail}"
            entry.update(seconds=round(time.monotonic() - sent, 1), outcome=problem)
            if exc.code not in (408, 429, 500, 502, 503, 504) or attempt == retries - 1:
                log.error("%s: giving up after attempt %d: %s", label, attempt + 1, problem)
                raise RuntimeError(problem) from exc
        except (urllib.error.URLError, OSError, ValueError) as exc:
            problem = f"{type(exc).__name__}: {exc}"
            entry.update(seconds=round(time.monotonic() - sent, 1), outcome=problem)
            if attempt == retries - 1:
                log.error("%s: giving up after attempt %d: %s", label, attempt + 1, problem)
                raise RuntimeError(problem) from exc
        wait = min(60, 5 * 2**attempt)
        log.warning(
            "%s: attempt %d/%d failed after %.0fs (%s); retrying in %ds",
            label,
            attempt + 1,
            retries,
            time.monotonic() - sent,
            problem,
            wait,
        )
        time.sleep(wait)
    raise AssertionError("unreachable")


def normalize(path: str) -> str:
    path = path.strip().strip("`'\"").replace("\\", "/")
    for prefix in ("/app/", "/testbed/", "a/", "b/", "./"):
        if path.startswith(prefix):
            path = path[len(prefix) :]
    return path.lstrip("/")


def parse_files(content: str) -> list[str] | None:
    """The `files` list of the model's JSON answer; None if no such answer is found."""
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL)
    candidates = re.findall(r"```(?:json)?\s*(.*?)```", content, flags=re.DOTALL) + [content]
    for candidate in candidates:
        start, end = candidate.find("{"), candidate.rfind("}")
        if start == -1 or end <= start:
            continue
        try:
            data = json.loads(candidate[start : end + 1])
        except ValueError:
            continue
        files = data.get("files") if isinstance(data, dict) else None
        if isinstance(files, list):
            out: list[str] = []
            for f in files:
                if isinstance(f, str) and (p := normalize(f)) and p not in out:
                    out.append(p)
            return out
    return None


def recognized(gold_file: str, predicted: list[str]) -> bool:
    """Exact match, or the model prefixed the path (`NodeBB/src/x.js` for `src/x.js`)."""
    return any(p == gold_file or p.endswith("/" + gold_file) for p in predicted)


# --- run --------------------------------------------------------------------------------------------------------
def short(instance_id: str) -> str:
    """instance_NodeBB__NodeBB-00c70ce7b05...-vnan -> NodeBB@00c70ce7"""
    match = re.match(r"instance_[^_]+__(.+?)-([0-9a-f]{8})", instance_id)
    return f"{match[1]}@{match[2]}" if match else instance_id


class Monitor:
    """Requests in flight, for the heartbeat."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.in_flight: dict[str, float] = {}

    def start(self, label: str) -> None:
        with self.lock:
            self.in_flight[label] = time.monotonic()

    def stop(self, label: str) -> None:
        with self.lock:
            self.in_flight.pop(label, None)

    def snapshot(self) -> list[tuple[str, float]]:
        now = time.monotonic()
        with self.lock:
            return sorted(((k, now - v) for k, v in self.in_flight.items()), key=lambda kv: -kv[1])


def grade_one(key: str, task: dict, text: str, gold: list[str], monitor: Monitor, transcripts: Path) -> dict:
    """Ask, grade, and save the whole exchange as a transcript; returns the results record."""
    label = short(task["instance_id"])
    transcript = {
        "instance_id": task["instance_id"],
        "repo": task["repo"],
        "started_at": now_iso(),
        "endpoint": BASE_URL,
        "request": request_body(task["repo"], text),
        "attempts": [],
        "response": None,
    }
    monitor.start(label)
    try:
        record = _grade_one(key, task, gold, label, transcript)
    except Exception as exc:  # a bug must not take the other tasks down
        log.exception("%s: unexpected failure", label)
        record = {
            "instance_id": task["instance_id"],
            "repo": task["repo"],
            "gold_files": gold,
            "status": "error",
            "error": f"{type(exc).__name__}: {exc}",
        }
    finally:
        monitor.stop(label)
    transcript["finished_at"] = now_iso()
    transcript["result"] = {k: v for k, v in record.items() if k not in ("answer", "usage")}
    # One file per ask, never overwritten: a task asked again (--retry-errors) keeps its earlier transcripts.
    stamp = transcript["started_at"].replace(":", "").replace("-", "")
    path = transcripts / f"{task['instance_id']}__{stamp}.json"
    try:
        transcripts.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(transcript, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        record["transcript"] = str(path.relative_to(transcripts.parent))
        log.debug("%s: transcript %s", label, path)
    except OSError as exc:
        log.error("%s: could not save the transcript %s: %s", label, path, exc)
    return record


def _grade_one(key: str, task: dict, gold: list[str], label: str, transcript: dict) -> dict:
    record = {
        "instance_id": task["instance_id"],
        "repo": task["repo"],
        "prompt_sha": PROMPT_SHA,
        "gold_files": gold,
        "gold_test_files": [f for f in gold_files(task["patch"]) if is_test_path(f)],
    }
    log.debug("%s: start (%d gold files)", label, len(gold))
    started = time.monotonic()
    try:
        reply = ask(key, transcript["request"], label, transcript["attempts"])
    except RuntimeError as exc:
        return {**record, "status": "error", "error": str(exc), "seconds": round(time.monotonic() - started, 1)}
    transcript["response"] = reply  # raw, including the reasoning text if the endpoint returns it
    choice = (reply.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    content = message.get("content") or ""
    transcript["thinking"] = message.get("reasoning_content") or message.get("reasoning")
    transcript["answer"] = content
    predicted = parse_files(content)
    record.update(
        finish_reason=choice.get("finish_reason"),
        usage=reply.get("usage"),
        seconds=round(time.monotonic() - started, 1),
        answer=content,
    )
    usage = reply.get("usage") or {}
    reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
    if choice.get("finish_reason") == "length":
        log.warning("%s: reply cut off at max_tokens (%s completion tokens)", label, usage.get("completion_tokens"))
    if reasoning is not None and reasoning >= THINKING_BUDGET:
        log.info("%s: thinking hit its budget (%d tokens)", label, reasoning)
    if predicted is None:
        tail = " ".join(content.split())[-300:]
        log.warning('%s: no {"files": [...]} in the answer; graded 0. Answer ends: %r', label, tail)
        return {**record, "status": "unparsed", "predicted_files": [], "recognized": [], "grade": 0.0}
    if not predicted:
        log.warning("%s: model answered with an empty file list", label)
    return {**record, **grade(gold, predicted)}


def grade(gold: list[str], predicted: list[str]) -> dict:
    """Recall over the gold files; precision over the predicted files that are not test files."""
    hits = [f for f in gold if recognized(f, predicted)]
    counted = [p for p in predicted if not is_test_path(p)]
    return {
        "status": "graded",
        "predicted_files": predicted,
        "predicted_test_files": [p for p in predicted if is_test_path(p)],
        "recognized": hits,
        "grade": len(hits) / len(gold),
        "precision": sum(any(recognized(g, [p]) for g in gold) for p in counted) / len(counted) if counted else 0.0,
    }


def summarize(records: list[dict], n_tasks: int, n_skipped: int) -> dict:
    graded = [r for r in records if r["status"] in ("graded", "unparsed")]
    grades = [r["grade"] for r in graded]
    by_repo: dict[str, list[float]] = {}
    for r in graded:
        by_repo.setdefault(r["repo"], []).append(r["grade"])
    return {
        "model": MODEL,
        "tasks": n_tasks,
        "prompt_sha": PROMPT_SHA,
        "skipped": n_skipped,
        "graded": len(graded),
        "unparsed": sum(r["status"] == "unparsed" for r in records),
        "errors": sum(r["status"] == "error" for r in records),
        "mean_grade": round(sum(grades) / len(grades), 4) if grades else None,
        "full_recognition": sum(g == 1.0 for g in grades),
        "full_recognition_rate": round(sum(g == 1.0 for g in grades) / len(grades), 4) if grades else None,
        "zero_recognition": sum(g == 0.0 for g in grades),
        "by_repo": {
            repo: {"n": len(g), "mean_grade": round(sum(g) / len(g), 4), "full": sum(x == 1.0 for x in g)}
            for repo, g in sorted(by_repo.items())
        },
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--hard", action="store_true", help="Use the HARD-51 subset (HF config 'hard')")
    parser.add_argument("--limit", type=int, help="Only the first N tasks")
    parser.add_argument("--instance", action="append", default=[], help="Only these instance ids (repeatable)")
    parser.add_argument(
        "--fields",
        default=",".join(DEFAULT_FIELDS),
        help=f"Description fields given to the model, comma-separated, from {','.join(FIELDS)} "
        f"(default: {','.join(DEFAULT_FIELDS)}; all three = the full PR description the benchmark's agents see)",
    )
    parser.add_argument("--concurrency", type=int, default=MAX_CONCURRENCY, help=f"Max {MAX_CONCURRENCY}")
    parser.add_argument("--out", type=Path, help="Results JSONL (default: recall-test/results/<config>-<fields>.jsonl)")
    parser.add_argument("--retry-errors", action="store_true", help="Ask again for tasks that ended in an error")
    parser.add_argument("--heartbeat", type=float, default=60, help="Seconds between heartbeat lines (0 = off)")
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Show debug lines on stderr too (always in the log)"
    )
    args = parser.parse_args(argv)

    fields = tuple(f.strip() for f in args.fields.split(",") if f.strip())
    if unknown := set(fields) - set(FIELDS):
        parser.error(f"unknown fields: {', '.join(sorted(unknown))}")
    if not 1 <= args.concurrency <= MAX_CONCURRENCY:
        parser.error(f"--concurrency must be 1..{MAX_CONCURRENCY} (the endpoint key allows {MAX_CONCURRENCY})")

    config = "hard" if args.hard else "default"
    results_dir = HERE / "results"
    out = args.out or results_dir / f"{config}-{'+'.join(fields)}.jsonl"
    log_path = setup_logging(out.with_suffix(".log"), args.verbose)
    log.info("=" * 100)
    log.info(
        "run start: model=%s endpoint=%s reasoning_effort=%s thinking_budget=%d max_tokens=%d concurrency=%d",
        MODEL,
        BASE_URL,
        REASONING_EFFORT,
        THINKING_BUDGET,
        MAX_TOKENS,
        args.concurrency,
    )
    log.info("config=%s fields=%s results=%s log=%s", config, ",".join(fields), out, log_path)
    tasks = load_tasks(config, results_dir / f"dataset-{config}.json")
    if args.instance:
        tasks = [t for t in tasks if t["instance_id"] in set(args.instance)]
    if args.limit:
        tasks = tasks[: args.limit]

    todo, skipped = [], []
    for task in tasks:
        text = description(task, fields)
        gold = [f for f in gold_files(task["patch"]) if not is_test_path(f)]
        leaked = [f for f in gold if mentioned(f, text)]
        if leaked or not gold:
            reason = "description names a gold file" if leaked else "gold patch touches only test files"
            log.debug("%s: skipped, %s %s", short(task["instance_id"]), reason, ", ".join(leaked))
            skipped.append(
                {
                    "instance_id": task["instance_id"],
                    "repo": task["repo"],
                    "status": "skipped",
                    "reason": reason,
                    "gold_files": gold,
                    "leaked_files": leaked,
                }
            )
        else:
            todo.append((task, text, gold))

    previous: dict[str, dict] = {}
    if out.is_file():
        for line in out.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except ValueError:  # a line cut off by a crash: that task is asked again
                log.warning("ignoring an unreadable line in %s: %.80s", out.name, line)
                continue
            previous[r["instance_id"]] = r
    keep = {
        i: r
        for i, r in previous.items()
        if r["status"] != "skipped"
        and r.get("prompt_sha") == PROMPT_SHA
        and not (args.retry_errors and r["status"] == "error")
    }
    if stale := sum(r["status"] != "skipped" and r.get("prompt_sha") != PROMPT_SHA for r in previous.values()):
        log.warning("%d earlier result(s) in %s came from another prompt; asking those tasks again", stale, out.name)
    # Grading rules may have changed since a kept answer was graded: grade it again from its saved file list.
    gold_now = {t[0]["instance_id"]: t[2] for t in todo}
    for i, r in keep.items():
        if r["status"] == "graded" and i in gold_now:
            keep[i] = {**r, "gold_files": gold_now[i], **grade(gold_now[i], r["predicted_files"])}
    pending = [t for t in todo if t[0]["instance_id"] not in keep]

    log.info(
        "%d tasks: %d skipped (%d name a gold file, %d only touch test files), %d to grade "
        "(%d already in %s, %d to ask now)",
        len(tasks),
        len(skipped),
        sum(bool(r["leaked_files"]) for r in skipped),
        sum(not r["leaked_files"] for r in skipped),
        len(todo),
        len(todo) - len(pending),
        out.name,
        len(pending),
    )

    out.parent.mkdir(parents=True, exist_ok=True)
    records = [keep[t[0]["instance_id"]] for t in todo if t[0]["instance_id"] in keep]
    selected = {t["instance_id"] for t in tasks}
    others = [r for i, r in previous.items() if i not in selected]  # from earlier runs on other tasks: kept as is
    # Rewrite the file without stale skip/error lines, then append as answers arrive.
    out.write_text("".join(json.dumps(r) + "\n" for r in others + skipped + records), encoding="utf-8")

    if pending:
        run_pending(pending, records, out, args.concurrency, args.heartbeat)

    summary = summarize(records, len(tasks), len(skipped))
    summary_path = out.with_suffix(".summary.json")
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    log.info("summary: %s", json.dumps({k: v for k, v in summary.items() if k != "by_repo"}))
    for repo, stats in summary["by_repo"].items():
        log.info("  %-40s n=%-4d mean=%.3f full=%d", repo, stats["n"], stats["mean_grade"], stats["full"])
    log.info("results: %s | summary: %s | log: %s", out, summary_path, log_path)


def setup_logging(path: Path, verbose: bool) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    log.setLevel(logging.DEBUG)
    log.propagate = False
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    to_file = logging.FileHandler(path, encoding="utf-8")
    to_file.setLevel(logging.DEBUG)
    to_stderr = logging.StreamHandler(sys.stderr)
    to_stderr.setLevel(logging.DEBUG if verbose else logging.INFO)
    for handler in (to_file, to_stderr):
        handler.setFormatter(fmt)
        log.addHandler(handler)
    return path


def fmt_duration(seconds: float) -> str:
    seconds = int(seconds)
    return (
        f"{seconds // 3600}h{seconds % 3600 // 60:02d}m" if seconds >= 3600 else f"{seconds // 60}m{seconds % 60:02d}s"
    )


def run_pending(pending: list, records: list[dict], out: Path, concurrency: int, heartbeat: float) -> None:
    key = api_key()
    monitor = Monitor()
    transcripts = out.with_suffix(".transcripts")
    log.info("transcripts: %s/", transcripts)
    started = time.monotonic()
    stats = {"done": 0, "grades": [], "full": 0, "errors": 0, "unparsed": 0, "tokens": 0}
    stop = threading.Event()

    def progress() -> str:
        done, grades = stats["done"], stats["grades"]
        elapsed = time.monotonic() - started
        eta = elapsed / done * (len(pending) - done) if done else 0
        mean = f"{sum(grades) / len(grades):.3f}" if grades else "-"
        return (
            f"{done}/{len(pending)} done, mean grade {mean}, full {stats['full']}, unparsed {stats['unparsed']}, "
            f"errors {stats['errors']}, {stats['tokens']:,} completion tokens, "
            f"elapsed {fmt_duration(elapsed)}, ETA {fmt_duration(eta) if done else '-'}"
        )

    def beat() -> None:
        while not stop.wait(heartbeat):
            flying = ", ".join(f"{label} {age:.0f}s" for label, age in monitor.snapshot()) or "none"
            log.info("heartbeat: %s | in flight: %s", progress(), flying)

    if heartbeat > 0:
        threading.Thread(target=beat, name="heartbeat", daemon=True).start()
    log.info("asking %d tasks, %d at a time", len(pending), concurrency)
    pool = ThreadPoolExecutor(concurrency, thread_name_prefix="ask")
    futures, recorded = [], set()
    try:
        with out.open("a", encoding="utf-8") as sink:
            futures = [pool.submit(grade_one, key, *t, monitor, transcripts) for t in pending]
            for future in as_completed(futures):
                recorded.add(future)
                record = future.result()
                records.append(record)
                sink.write(json.dumps(record) + "\n")
                sink.flush()
                stats["done"] += 1
                stats["tokens"] += (record.get("usage") or {}).get("completion_tokens") or 0
                label = short(record["instance_id"])
                if record["status"] == "error":
                    stats["errors"] += 1
                    log.error("[%d/%d] %s: ERROR %s", stats["done"], len(pending), label, record["error"][:200])
                else:
                    stats["grades"].append(record["grade"])
                    stats["full"] += record["grade"] == 1.0
                    stats["unparsed"] += record["status"] == "unparsed"
                    usage = record.get("usage") or {}
                    reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
                    log.info(
                        "[%d/%d] %s: grade %.2f (%d/%d gold, %d predicted, precision %.2f) %s, %ss, %s tokens "
                        "(%s thinking), finish=%s",
                        stats["done"],
                        len(pending),
                        label,
                        record["grade"],
                        len(record["recognized"]),
                        len(record["gold_files"]),
                        len(record["predicted_files"]),
                        record.get("precision", 0.0),
                        record["status"],
                        record.get("seconds"),
                        usage.get("completion_tokens"),
                        reasoning,
                        record.get("finish_reason"),
                    )
                    log.debug("%s: gold=%s predicted=%s", label, record["gold_files"], record["predicted_files"])
                if stats["done"] % 10 == 0 and stats["done"] < len(pending):
                    log.info("progress: %s", progress())
    except KeyboardInterrupt:
        flying = len(monitor.snapshot())
        log.warning(
            "interrupted: dropping queued tasks, waiting for %d in-flight request(s); Ctrl-C again to abort", flying
        )
        pool.shutdown(wait=True, cancel_futures=True)
        late = [f.result() for f in futures if f.done() and not f.cancelled() and f not in recorded]
        with out.open("a", encoding="utf-8") as sink:
            for record in late:
                if record["status"] != "error":
                    records.append(record)
                    sink.write(json.dumps(record) + "\n")
        log.warning("stopped: %s; saved %d late answer(s). Re-run the same command to continue.", progress(), len(late))
        raise SystemExit(130)
    finally:
        stop.set()
        pool.shutdown(wait=False, cancel_futures=True)
    log.info("finished: %s", progress())


if __name__ == "__main__":
    main()
