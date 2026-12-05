#!/usr/bin/env python3
"""Direct (no harness) reproduction of the thinking-cap issue on the e-infra endpoint.

Replays recall-test prompts (taken verbatim from saved transcripts) as single chat-completion requests and reports,
per reply: reasoning tokens, answer tokens, whether vLLM's thinking_token_budget cut the thinking, and whether the
visible answer is clean JSON or the model kept reasoning in the answer ("spill").

Stdlib only; key from E_INFRA_API_TOKEN (env or ../.env). At most 3 requests in flight (the key's limit, shared with
any harness run). Usage:

    python3 thinking-issue/direct_probe.py                                  # both models, default task set, budget 16384
    python3 thinking-issue/direct_probe.py --models deepseek-v4.1-flash --budget none --repeat 2
    python3 thinking-issue/direct_probe.py --tasks 2657804c1,abd80417 --effort medium
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE_URL = "https://llm.ai.e-infra.cz/v1"
TRANSCRIPTS = ROOT / "recall-test" / "results-deepseek-v4.1-flash" / "default-problem_statement.transcripts"
# DeepSeek hit the 16384 budget on all of these in the recall run; the first six then kept reasoning in the answer
# (all unparsed), the last two answered cleanly after the cut. GLM thought 192-2799 tokens on the same tasks.
DEFAULT_TASKS = "2657804c1,0fd88717c,abd80417,9d25c18b,89b12b34,c8117f446,04998908b,7b8bffd76"
lock = threading.Lock()


def api_key() -> str:
    if key := os.environ.get("E_INFRA_API_TOKEN"):
        return key
    for line in (ROOT / ".env").read_text().splitlines():
        name, _, value = line.strip().removeprefix("export ").partition("=")
        if name.strip() == "E_INFRA_API_TOKEN":
            return value.strip().strip("'\"")
    sys.exit("E_INFRA_API_TOKEN not set")


def load_prompt(fragment: str) -> tuple[str, list[dict]]:
    hits = sorted(TRANSCRIPTS.glob(f"*{fragment}*.json"))
    if not hits:
        sys.exit(f"no transcript matches {fragment!r} in {TRANSCRIPTS}")
    t = json.loads(hits[0].read_text())
    return t["instance_id"], t["request"]["messages"]


def classify(content: str) -> str:
    """clean: the answer is just the JSON (optionally fenced); spill: JSON plus prose; nojson: no parsable files list."""
    body = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip())
    try:
        if isinstance(json.loads(body).get("files"), list):
            return "clean"
    except (ValueError, AttributeError):
        pass
    return "spill" if re.search(r'\{\s*"files"\s*:\s*\[[^\]]*\]\s*\}', content) else "nojson"


def ask(model: str, iid: str, messages: list[dict], args, key: str, out: Path) -> None:
    body = {"model": model, "messages": messages, "max_tokens": args.max_tokens}
    if args.effort != "none":
        body["reasoning_effort"] = args.effort
    if args.budget != "none":
        body["thinking_token_budget"] = int(args.budget)
    req = urllib.request.Request(
        f"{BASE_URL}/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    t0 = time.time()
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=3600) as r:
                reply = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < 5:
                time.sleep(10 * (attempt + 1))
                continue
            with lock:
                print(f"{model:22} {iid[:48]:48} HTTP {e.code}: {e.read()[:200]!r}", flush=True)
            return
    choice = reply["choices"][0]
    msg = choice["message"]
    usage = reply.get("usage") or {}
    reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
    answer_tokens = (usage.get("completion_tokens") or 0) - reasoning
    content = msg.get("content") or ""
    thinking = msg.get("reasoning_content") or msg.get("reasoning") or ""
    cut = args.budget != "none" and reasoning >= int(args.budget)
    verdict = classify(content)
    name = f"{model}__{iid[:60]}__{args.effort}_{args.budget}__{int(t0)}.json"
    (out / name).write_text(json.dumps({"request": body, "response": reply}, indent=1))
    with lock:
        print(
            f"{model:22} {iid[:48]:48} think={reasoning:6d} answer={answer_tokens:6d} cut={'YES' if cut else 'no ':3} "
            f"finish={choice.get('finish_reason'):6} answer={verdict:6} {time.time() - t0:5.0f}s  "
            f"think_end={thinking[-60:]!r}",
            flush=True,
        )


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--models", default="deepseek-v4.1-flash,glm-5.3-flash")
    p.add_argument("--tasks", default=DEFAULT_TASKS, help="comma-separated instance-id fragments")
    p.add_argument("--budget", default="16384", help="thinking_token_budget, or 'none' to omit it")
    p.add_argument("--effort", default="high", help="reasoning_effort, or 'none' to omit it")
    p.add_argument("--max-tokens", type=int, default=64000)
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--concurrency", type=int, default=3, choices=(1, 2, 3))
    p.add_argument("--out", type=Path, default=HERE / "out" / "direct")
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    key = api_key()
    prompts = [load_prompt(f) for f in args.tasks.split(",")]
    print(f"effort={args.effort} budget={args.budget} max_tokens={args.max_tokens} -> {args.out}", flush=True)
    with ThreadPoolExecutor(args.concurrency) as pool:
        for _ in range(args.repeat):
            for model in args.models.split(","):
                for iid, messages in prompts:
                    pool.submit(ask, model, iid, messages, args, key, args.out)


if __name__ == "__main__":
    main()
