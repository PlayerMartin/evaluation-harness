"""Recall test: can a model name the files a SWE-bench Pro fix touches without seeing the code?"""

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.dataset import read_split
from evalharness.files import write_atomic
from evalharness.run_setup import Setup, load_setup, read_api_key

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent
SETUP = "swe-bench-pro-v2/glm-dev"  # run setup in setups/: dataset, split, endpoint, model, concurrency
FIELDS = ("problem_statement", "requirements", "interface")
FIELD_TITLES = {"problem_statement": "", "requirements": "Requirements", "interface": "New Interfaces"}
REQUIREMENTS_HEADER = "\n## Requirements\n"
INTERFACE_HEADER = "\n## New Interfaces\n"

# Test code, test data and test helpers: left out of the gold files, and of precision if the model lists them anyway.
TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|testdata|test_data|testenv|testing|fixtures?|__fixtures__|__mocks__|__snapshots__|spec|e2e)/"
    r"|(^|/)(test_[^/]*\.py|[^/]*_test\.py|conftest\.py|[^/]*_test\.go|[^/]*[.\-](test|spec)\.[cm]?[jt]sx?)$"
)
DIFF_HEADER = re.compile(r"^diff --git a/(\S+) b/(\S+)$", re.MULTILINE)
# The last such object in the answer counts, also inside a code fence or after prose.
FILES_OBJECT = re.compile(r'\{\s*"files"\s*:\s*\[[^\]]*\]\s*\}')
SYSTEM_PROMPT = (
    "You will be given a repository name and a task description. You do NOT have access to the code. From your "
    "knowledge of the repository, name every file that has to be modified (or created) to implement the task. Do not "
    "include test files (tests, test data, fixtures, test helpers).\n\n"
    "Answer with only a JSON object of this form and nothing else:\n"
    '{"files": ["path/relative/to/repo/root.ext", "..."]}'
)
REQUEST_TIMEOUT = 3 * 3600  # max effort without a thinking budget can think for a long time
BUSY_WAIT = 10  # seconds before re-sending a request rejected with 429 max_parallel_requests
BUSY_TRIES = 60


@dataclass(frozen=True)
class RecallTask:
    id: str
    repo: str
    problem_statement: str
    requirements: str
    interface: str
    gold_patch: str

    @property
    def patch_files(self) -> list[str]:
        """Files the gold patch touches (modified, added, deleted; both sides of a rename)."""
        files: list[str] = []
        for old, new in DIFF_HEADER.findall(self.gold_patch):
            for path in (old, new):
                if path not in files:
                    files.append(path)
        return files

    @property
    def gold_files(self) -> list[str]:
        return [f for f in self.patch_files if not is_test_path(f)]

    def description(self, fields: tuple[str, ...]) -> str:
        texts = {
            "problem_statement": self.problem_statement,
            "requirements": self.requirements,
            "interface": self.interface,
        }
        parts = []
        for field in fields:
            text = texts[field]
            if not text:
                continue
            title = FIELD_TITLES[field]
            parts.append(f"## {title}\n{text}" if title else text)
        return "\n\n".join(parts)

    def leaked_files(self, fields: tuple[str, ...]) -> list[str]:
        text = self.description(fields)
        return [f for f in self.gold_files if mentioned(f, text)]


# --- pure logic -------------------------------------------------------------------------------------------------
def is_test_path(path: str) -> bool:
    return TEST_PATH.search(path) is not None


def mentioned(path: str, text: str) -> bool:
    """True if the text names the path, or a tail of it with at least one directory (`posts/cache.js`).

    A prefix is allowed (`/app/src/x.js`); a longer name is not (`otherposts/cache.js`, `cache.json`).
    """
    parts = path.split("/")
    tails = ["/".join(parts[i:]) for i in range(len(parts) - 1)] or [path]
    return any(re.search(rf"(?<![\w\-]){re.escape(tail)}(?![\w\-/])", text) for tail in tails)


def split_instruction(task_id: str, instruction: str) -> tuple[str, str, str]:
    """problem_statement, requirements, interface: the three upstream fields joined in the PR description."""
    match = re.search(r"<pr_description>\n(.*)\n</pr_description>", instruction, re.DOTALL)
    if match is None or match[1].count(REQUIREMENTS_HEADER) != 1 or match[1].count(INTERFACE_HEADER) > 1:
        raise EvalHarnessError(f"{task_id}: instruction.md has an unexpected PR description layout")
    problem, _, rest = match[1].partition(REQUIREMENTS_HEADER)
    requirements, _, interface = rest.partition(INTERFACE_HEADER)
    return problem.strip(), requirements.strip(), interface.strip()


def normalize(path: str) -> str:
    path = path.strip().strip("`'\"").replace("\\", "/")
    for prefix in ("/app/", "/testbed/", "a/", "b/", "./"):
        if path.startswith(prefix):
            path = path[len(prefix) :]
    return path.lstrip("/")


def parse_files(answer: str) -> list[str] | None:
    """The `files` list of the model's answer; None if the answer has none."""
    answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.DOTALL)
    for candidate in reversed(FILES_OBJECT.findall(answer)):
        try:
            files = json.loads(candidate)["files"]
        except ValueError:
            continue
        paths: list[str] = []
        for item in files:
            path = normalize(item) if isinstance(item, str) else ""
            if path and path not in paths:
                paths.append(path)
        return paths
    return None


def recognized(gold_file: str, predicted: list[str]) -> bool:
    """Exact match, or the model prefixed the path (`NodeBB/src/x.js` for `src/x.js`)."""
    return any(p == gold_file or p.endswith("/" + gold_file) for p in predicted)


def grade(gold: list[str], predicted: list[str]) -> dict:
    """Recall over the gold files; precision over the predicted files that are not test files."""
    hits = [f for f in gold if recognized(f, predicted)]
    counted = [p for p in predicted if not is_test_path(p)]
    correct = sum(any(recognized(g, [p]) for g in gold) for p in counted)
    return {
        "status": "graded",
        "predicted_files": predicted,
        "predicted_test_files": [p for p in predicted if is_test_path(p)],
        "recognized": hits,
        "grade": len(hits) / len(gold),
        "precision": correct / len(counted) if counted else 0.0,
    }


def request_body(setup: Setup, repo: str, description: str) -> dict:
    # SETUP-8: thinking goes verbatim as reasoning_effort (off as none), no thinking budget; max_tokens is the only cap.
    return {
        "model": setup.model.id,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"Repository: {repo}\n\n<task_description>\n{description}\n</task_description>",
            },
        ],
        "max_completion_tokens": setup.model.max_tokens,
        "reasoning_effort": "none" if setup.model.thinking == "off" else setup.model.thinking,
    }


def run_config(setup: Setup, fields: tuple[str, ...]) -> dict:
    """What decides the answers; a results dir holds answers of one config only."""
    return {
        "dataset": setup.dataset,
        "split": setup.split,
        "base_url": setup.endpoint.base_url,
        "model": setup.model.id,
        "thinking": setup.model.thinking,
        "max_tokens": setup.model.max_tokens,
        "fields": list(fields),
        "prompt_sha": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()[:12],
    }


def answer_record(task: RecallTask, reply: dict, seconds: float) -> dict:
    choice = (reply.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    usage = reply.get("usage") or {}
    record = {
        "id": task.id,
        "repo": task.repo,
        "gold_files": task.gold_files,
        "finish_reason": choice.get("finish_reason"),
        "prompt_tokens": usage.get("prompt_tokens"),
        "cached_tokens": (usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
        "seconds": round(seconds, 1),
    }
    predicted = parse_files(message.get("content") or "")
    if predicted is None:
        return {**record, "status": "unparsed", "predicted_files": [], "recognized": [], "grade": 0.0}
    return {**record, **grade(task.gold_files, predicted)}


def summarize(config: dict, records: list[dict], skipped: list[dict]) -> dict:
    graded = [r for r in records if r["status"] in ("graded", "unparsed")]
    grades = [r["grade"] for r in graded]
    by_repo: dict[str, list[float]] = {}
    for r in graded:
        by_repo.setdefault(r["repo"], []).append(r["grade"])
    return {
        **config,
        "tasks": len(records) + len(skipped),
        "skipped_leak": sum(bool(s["leaked_files"]) for s in skipped),
        "skipped_tests_only": sum(not s["leaked_files"] for s in skipped),
        "graded": len(graded),
        "unparsed": sum(r["status"] == "unparsed" for r in records),
        "errors": sum(r["status"] == "error" for r in records),
        "cut_off": sum(r.get("finish_reason") == "length" for r in graded),
        "mean_grade": round(sum(grades) / len(grades), 4) if grades else None,
        "full_recognition": sum(g == 1.0 for g in grades),
        "full_recognition_rate": round(sum(g == 1.0 for g in grades) / len(grades), 4) if grades else None,
        "zero_recognition": sum(g == 0.0 for g in grades),
        "mean_precision": round(sum(r.get("precision", 0.0) for r in graded) / len(graded), 4) if graded else None,
        "completion_tokens": sum(r.get("completion_tokens") or 0 for r in graded),
        "by_repo": {
            repo: {"n": len(g), "mean_grade": round(sum(g) / len(g), 4), "full": sum(x == 1.0 for x in g)}
            for repo, g in sorted(by_repo.items())
        },
    }


# --- I/O --------------------------------------------------------------------------------------------------------
def load_tasks(dataset_dir: Path, split: str) -> list[RecallTask]:
    split_ids = set(getattr(read_split(dataset_dir), split))
    tasks = []
    for line in (dataset_dir / "index.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["id"] not in split_ids:
            continue
        task_dir = dataset_dir / "tasks" / row["id"]
        if not task_dir.is_dir():
            raise EvalHarnessError(f"{task_dir} not found; run `evalharness prepare {dataset_dir.name}`")
        instruction = (task_dir / "instruction.md").read_text(encoding="utf-8")
        problem, requirements, interface = split_instruction(row["id"], instruction)
        patch = (task_dir / "solution" / "gold_patch.diff").read_text(encoding="utf-8")
        tasks.append(RecallTask(row["id"], row["stratum"], problem, requirements, interface, patch))
    return tasks


def post(url: str, key: str, body: dict) -> dict:
    """POST, re-sending only while the key is busy: a 429 comes back at once, before the model does any work."""
    data = json.dumps(body).encode()
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    for _ in range(BUSY_TRIES):
        request = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            detail = " ".join(exc.read().decode(errors="replace").split())[:300]
            if exc.code != 429:
                raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
        time.sleep(BUSY_WAIT)
    raise RuntimeError(f"HTTP 429 on all {BUSY_TRIES} tries")


def ask(setup: Setup, key: str, task: RecallTask, fields: tuple[str, ...], transcripts: Path) -> dict:
    """Ask, grade and save the whole exchange; any failure becomes an error record, re-asked on the next run."""
    body = request_body(setup, task.repo, task.description(fields))
    transcript: dict = {"id": task.id, "request": body, "started_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    started = time.monotonic()
    try:
        reply = post(f"{setup.endpoint.base_url.rstrip('/')}/chat/completions", key, body)
        record = answer_record(task, reply, time.monotonic() - started)
        message = ((reply.get("choices") or [{}])[0]).get("message") or {}
        transcript["thinking"] = message.get("reasoning_content") or message.get("reasoning")
        transcript["answer"] = message.get("content")
        transcript["response"] = reply
    except Exception as exc:  # one task's failure must not stop the others
        record = {
            "id": task.id,
            "repo": task.repo,
            "status": "error",
            "error": f"{type(exc).__name__}: {exc}",
            "seconds": round(time.monotonic() - started, 1),
        }
    transcript["record"] = record
    write_atomic(transcripts / f"{task.id}.json", json.dumps(transcript, indent=2, ensure_ascii=False) + "\n")
    return record


def read_records(path: Path) -> dict[str, dict]:
    records: dict[str, dict] = {}
    if not path.is_file():
        return records
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except ValueError:  # a line cut off by a crash: that task is asked again
            continue
        records[record["id"]] = record
    return records


def check_config(path: Path, config: dict) -> None:
    if not path.is_file():
        write_atomic(path, json.dumps(config, indent=2) + "\n")
        return
    if json.loads(path.read_text(encoding="utf-8")) != config:
        raise EvalHarnessError(f"{path}: results come from another config; use another --out or delete the dir")


def progress_line(done: int, total: int, record: dict) -> str:
    head = f"[{done}/{total}] {record['id']}"
    if record["status"] == "error":
        return f"{head}: ERROR {record['error'][:200]}"
    return (
        f"{head}: {record['status']} grade {record['grade']:.2f} ({len(record['recognized'])}/"
        f"{len(record['gold_files'])} gold, {len(record['predicted_files'])} predicted), "
        f"{record['completion_tokens']} tokens ({record['reasoning_tokens']} thinking), "
        f"finish={record['finish_reason']}, {record['seconds']}s"
    )


def run(fields: tuple[str, ...], out: Path | None) -> None:
    setup = load_setup(PROJECT / "setups" / f"{SETUP}.yaml")
    key = read_api_key(setup.endpoint.api_key_env, PROJECT / ".env")
    tasks = load_tasks(PROJECT / "datasets" / setup.dataset, setup.split)
    results_dir = out or HERE / "results" / f"{setup.name}-{'+'.join(fields)}"
    results_dir.mkdir(parents=True, exist_ok=True)
    config = run_config(setup, fields)
    check_config(results_dir / "config.json", config)

    to_grade: list[RecallTask] = []
    skipped: list[dict] = []
    for task in tasks:
        leaked = task.leaked_files(fields)
        if leaked or not task.gold_files:
            skipped.append({"id": task.id, "repo": task.repo, "status": "skipped", "leaked_files": leaked})
        else:
            to_grade.append(task)

    results_path = results_dir / "results.jsonl"
    previous = read_records(results_path)
    kept = [previous[t.id] for t in to_grade if t.id in previous and previous[t.id]["status"] != "error"]
    # Grading rules may have changed since: grade kept answers again from their saved file lists.
    gold = {t.id: t.gold_files for t in to_grade}
    records = [{**r, **grade(gold[r["id"]], r["predicted_files"])} if r["status"] == "graded" else r for r in kept]
    kept_ids = {r["id"] for r in records}
    pending = [t for t in to_grade if t.id not in kept_ids]
    write_atomic(results_path, "".join(json.dumps(r) + "\n" for r in skipped + records))
    print(
        f"{len(tasks)} tasks ({setup.split}): {len(skipped)} skipped, {len(records)} already answered, "
        f"{len(pending)} to ask; results in {results_dir}"
    )

    transcripts = results_dir / "transcripts"
    transcripts.mkdir(exist_ok=True)
    pool = ThreadPoolExecutor(setup.concurrency)
    futures = [pool.submit(ask, setup, key, t, fields, transcripts) for t in pending]
    saved: set[Future[dict]] = set()
    try:
        with results_path.open("a", encoding="utf-8") as sink:
            for future in as_completed(futures):
                saved.add(future)
                record = future.result()
                records.append(record)
                sink.write(json.dumps(record) + "\n")
                sink.flush()
                print(progress_line(len(saved), len(pending), record))
    except KeyboardInterrupt:
        print("interrupted: waiting for the requests in flight; re-run the same command to continue")
        pool.shutdown(wait=True, cancel_futures=True)
        late = [f.result() for f in futures if f.done() and not f.cancelled() and f not in saved]
        with results_path.open("a", encoding="utf-8") as sink:
            sink.write("".join(json.dumps(r) + "\n" for r in late))
        raise SystemExit(130)
    pool.shutdown()

    summary = summarize(config, records, skipped)
    write_atomic(results_dir / "summary.json", json.dumps(summary, indent=2) + "\n")
    print(
        f"graded {summary['graded']}, mean grade {summary['mean_grade']}, full {summary['full_recognition']}, "
        f"zero {summary['zero_recognition']}, precision {summary['mean_precision']}, unparsed {summary['unparsed']}, "
        f"cut off {summary['cut_off']}, errors {summary['errors']}"
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fields",
        default="problem_statement",
        help=f"Description fields given to the model, comma-separated, from {','.join(FIELDS)}",
    )
    parser.add_argument(
        "--out", type=Path, help="Results dir (default: other/recall-test/results/<setup name>-<fields>/)"
    )
    args = parser.parse_args(argv)
    fields = tuple(f.strip() for f in args.fields.split(",") if f.strip())
    unknown = sorted(set(fields) - set(FIELDS))
    if unknown or not fields:
        parser.error(f"--fields: unknown or none: {', '.join(unknown)}")
    try:
        run(fields, args.out)
    except EvalHarnessError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
