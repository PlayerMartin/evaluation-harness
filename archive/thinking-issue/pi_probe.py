#!/usr/bin/env python3
"""Harness reproduction: the same recall prompts through Pi, configured exactly as evalharness configures it.

The Pi agent dir is built by evalharness itself (pi_dir.build on agents/<agent>.yaml), so models.json, the thinking
level and the thinking_token_budget compat field are the ones a trial gets. Pi talks to a local logging proxy that
forwards to the endpoint, so the exact request bodies Pi sends are saved next to the session.

Modes:
  notools  Pi with --no-tools and the recall system prompt: the direct request, but built and sent by Pi.
  agent    Pi with its default coding prompt, in an empty dir, with only the write tool; the model must save its
           answer with it. Only write: with bash/read the probe is not sandboxed, and DeepSeek then searched the host
           for the instance id (found the recall-test dataset with the gold patches). Shows what a cut thinking phase does in an agent loop: Pi ends the run on the first reply
           without a tool call, so reasoning spilled into text ends the run with no answer.json.

Run from the repo root (needs the built Pi runtime: `evalharness runtime build 1.5.2`):

    uv run python thinking-issue/pi_probe.py --agent agents/deepseek-flash-high.yaml --mode agent
    uv run python thinking-issue/pi_probe.py --agent agents/glm-flash-high.yaml --mode notools --tasks 2657804c1
    uv run python thinking-issue/pi_probe.py --agent agents/deepseek-flash-max.yaml --no-budget   # max, no thinking cap
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))

from direct_probe import DEFAULT_TASKS, api_key, classify, load_prompt  # noqa: E402
from evalharness import pi_dir  # noqa: E402
from evalharness.config import load_agent  # noqa: E402
from evalharness.pi_runtime import require_runtime  # noqa: E402

AGENT_SUFFIX = (
    "\n\nYou have no copy of the repository; answer from memory. When you have decided, use the "
    'write tool to save your answer to answer.json in the current directory, as {"files": [...]}, and stop.'
)
lock = threading.Lock()


def start_proxy(upstream: str, log_dir: Path) -> str:
    """Forward every request to the endpoint, streaming the reply back; save each request body in its case dir."""
    counter = [0]

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *a):  # quiet
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            with lock:
                counter[0] += 1
                n = counter[0]
            # Pi posts to /v1/<case>/chat/completions; the case tag picks where the request body is saved.
            _, _, case, rest = self.path.split("/", 3)
            try:
                log_dir.joinpath(case, f"request-{n:03d}.json").write_text(json.dumps(json.loads(body), indent=1))
            except (ValueError, OSError):
                pass
            headers = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "content-length")}
            req = urllib.request.Request(f"{upstream}/{rest}", data=body, headers=headers)
            try:
                resp = urllib.request.urlopen(req, timeout=3600)
            except urllib.error.HTTPError as e:
                resp = e
            self.send_response(resp.status if hasattr(resp, "status") else resp.code)
            for k, v in resp.headers.items():
                if k.lower() not in ("transfer-encoding", "content-length", "connection"):
                    self.send_header(k, v)
            self.end_headers()
            while chunk := resp.read1(65536) if hasattr(resp, "read1") else resp.read(65536):
                self.wfile.write(chunk)
                self.wfile.flush()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}/v1"


def summarize(session_dir: Path) -> list[dict]:
    replies = []
    for f in session_dir.rglob("*.jsonl"):
        for line in f.read_text().splitlines():
            e = json.loads(line)
            m = e.get("message") if isinstance(e.get("message"), dict) else None
            if not m or m.get("role") != "assistant":
                continue
            blocks = m.get("content") or []
            replies.append(
                {
                    "stop": m.get("stopReason"),
                    "output_tokens": (m.get("usage") or {}).get("output"),
                    "reasoning_tokens": (m.get("usage") or {}).get("reasoning"),
                    "thinking_chars": sum(len(b.get("thinking") or "") for b in blocks if b.get("type") == "thinking"),
                    "text": "".join(b.get("text") or "" for b in blocks if b.get("type") == "text"),
                    "tools": [b.get("name") for b in blocks if b.get("type") == "toolCall"],
                }
            )
    return replies


def run_one(args, fragment: str, pi_bin: Path, proxy_url: str) -> None:
    mode, out = args.mode, args.out
    iid, messages = load_prompt(fragment)
    system, user = messages[0]["content"], messages[1]["content"]
    agent = load_agent(args.agent, {"thinking": args.thinking} if args.thinking else None)
    tag = f"{agent.thinking}{'-nobudget' if args.no_budget else ''}"
    case = out / f"{agent.model}__{mode}__{tag}__{iid[:60]}__{int(time.time())}"
    agent_dir, sessions, work = case / "agent-dir", case / "sessions", case / "work"
    pi_dir.build(agent, agent_dir)
    models = json.loads((agent_dir / "models.json").read_text())
    for provider in models["providers"].values():
        provider["baseUrl"] = proxy_url + f"/{case.name}"  # path tags requests per case
        if args.no_budget:  # what cerit.yaml without thinking_budget_field would generate: no thinking_token_budget
            for model in provider["models"]:
                model.pop("compat", None)
    (agent_dir / "models.json").write_text(json.dumps(models, indent=2))
    sessions.mkdir()
    work.mkdir()
    cmd = [str(pi_bin / "pi"), "--print", "--mode", "json", "--session-dir", str(sessions)]
    cmd += ["--provider", next(iter(models["providers"])), "--model", agent.model]
    if agent.thinking:
        cmd += ["--thinking", agent.thinking]
    if mode == "notools":
        cmd += ["--no-tools", "--system-prompt", system, user]
    else:
        cmd += ["--tools", "write", user + AGENT_SUFFIX]
    env = {**os.environ, "PI_CODING_AGENT_DIR": str(agent_dir), "PATH": f"{pi_bin}:{os.environ['PATH']}"}
    env.setdefault("E_INFRA_API_TOKEN", api_key())
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    (case / "pi-stdout.jsonl").write_text(proc.stdout)
    (case / "pi-stderr.txt").write_text(proc.stderr)
    replies = summarize(sessions)
    (case / "replies.json").write_text(json.dumps(replies, indent=1))
    last = replies[-1] if replies else {}
    if mode == "notools":
        outcome = f"answer={classify(last.get('text', '')):6}"
    else:
        answer = work / "answer.json"
        outcome = f"answer.json={'written' if answer.is_file() else 'MISSING'}"
    with lock:
        print(
            f"{agent.model:20} {mode:7} {tag:12} {iid[:44]:44} turns={len(replies):2} "
            f"think_tokens={[r['reasoning_tokens'] for r in replies]} out_tokens={[r['output_tokens'] for r in replies]} "
            f"text_chars={[len(r['text']) for r in replies]} tools={[r['tools'] for r in replies]} "
            f"last_stop={last.get('stop')} {outcome} {time.time() - t0:.0f}s exit={proc.returncode}",
            flush=True,
        )


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--agent", type=Path, default=ROOT / "agents" / "deepseek-flash-high.yaml")
    p.add_argument("--mode", choices=("notools", "agent"), default="agent")
    p.add_argument("--tasks", default=DEFAULT_TASKS)
    p.add_argument("--thinking", help="override the agent's thinking level, e.g. max")
    p.add_argument("--no-budget", action="store_true", help="drop thinking_token_budget (cerit.yaml without the field)")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--concurrency", type=int, default=3, choices=(1, 2, 3))
    p.add_argument("--out", type=Path, default=HERE / "out" / "pi")
    args = p.parse_args()
    args.out = args.out.resolve()  # Pi runs in its own work dir
    agent = load_agent(args.agent, {"thinking": args.thinking} if args.thinking else None)
    pi_bin = require_runtime(ROOT, agent.pi_version) / "glibc" / "bin"
    args.out.mkdir(parents=True, exist_ok=True)
    proxy_url = start_proxy(agent.endpoint_config.base_url.rstrip("/"), args.out)
    print(f"agent={args.agent} model={agent.model} thinking={agent.thinking} no_budget={args.no_budget} "
          f"mode={args.mode} -> {args.out}", flush=True)
    with ThreadPoolExecutor(args.concurrency) as pool:
        futures = [
            pool.submit(run_one, args, f, pi_bin, proxy_url)
            for _ in range(args.repeat)
            for f in args.tasks.split(",")
        ]
        for f in futures:
            f.result()


if __name__ == "__main__":
    main()
