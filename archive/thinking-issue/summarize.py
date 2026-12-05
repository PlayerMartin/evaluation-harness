#!/usr/bin/env python3
"""One table over every probe result saved in thinking-issue/out/ (direct_probe.py and pi_probe.py runs).

Usage: python3 thinking-issue/summarize.py
"""

from __future__ import annotations

import json
import statistics as st
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parent / "out"
groups: dict[tuple, list[dict]] = defaultdict(list)

# direct_probe.py: one JSON per request
for f in OUT.glob("*direct*/*.json"):
    d = json.loads(f.read_text())
    req, resp = d["request"], d["response"]
    u = resp.get("usage") or {}
    think = (u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
    budget = req.get("thinking_token_budget")
    finish = resp["choices"][0].get("finish_reason")
    groups[("direct", req["model"], req.get("reasoning_effort"), budget or "none")].append(
        {"think": think, "cut": bool(budget and think >= budget), "length": finish == "length", "failed": finish == "length"}
    )

# pi_probe.py: one dir per Pi run; "failed" = the run ended without the answer (agent mode)
for case in OUT.glob("*pi-agent/*/"):
    req_files = sorted(case.glob("request-*.json"))
    if not req_files or not (case / "replies.json").is_file():
        continue  # run was stopped before Pi finished
    req = json.loads(req_files[0].read_text())
    replies = [  # from Pi's session: usage.reasoning per assistant reply
        m
        for f in case.glob("sessions/**/*.jsonl")
        for line in f.read_text().splitlines()
        if isinstance(m := json.loads(line).get("message"), dict) and m.get("role") == "assistant"
    ]
    budget = req.get("thinking_token_budget")
    thinks = [(r.get("usage") or {}).get("reasoning") or 0 for r in replies]
    groups[("pi-agent", req["model"], req.get("reasoning_effort"), budget or "none")].append(
        {
            "think": max(thinks, default=0),
            "cut": bool(budget and any(t >= budget for t in thinks)),
            "length": any(r.get("stopReason") == "length" for r in replies),
            "failed": not (case / "work" / "answer.json").is_file(),
        }
    )

print(f"{'mode':9} {'model':20} {'effort':6} {'budget':6} {'n':>2} {'think med':>9} {'max':>6} "
      f"{'cut@budget':>10} {'len@64k':>7} {'failed':>6}")
for key in sorted(groups, key=lambda k: (k[0], k[2] or "", str(k[3]), k[1])):
    rows = groups[key]
    t = [r["think"] for r in rows]
    print(f"{key[0]:9} {key[1]:20} {key[2] or '-':6} {key[3]!s:6} {len(rows):2} {st.median(t):9.0f} {max(t):6} "
          f"{sum(r['cut'] for r in rows):10} {sum(r['length'] for r in rows):7} {sum(r['failed'] for r in rows):6}")
print("\nfailed: direct = reply ended at max_tokens; pi-agent = run ended with no answer.json "
      "(Pi stops on the first reply without a tool call). think = largest reasoning count of a reply in the run.")
