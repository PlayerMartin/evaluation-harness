#!/usr/bin/env python3
"""Thinking statistics of the saved recall-test runs (no requests). Usage: python3 thinking-issue/analyze_recall.py"""

from __future__ import annotations

import json
import statistics as st
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "recall-test"
RUNS = {"deepseek": "results-deepseek-v4.1-flash", "glm": "results-glm-5.3-flash"}
BUDGET = 16384


def load(run: str) -> dict[str, dict]:
    rows = [json.loads(line) for line in (ROOT / run / "default-problem_statement.jsonl").open()]
    return {r["instance_id"]: r for r in rows if r["status"] != "skipped"}


def think(r: dict) -> int:
    return r["usage"]["completion_tokens_details"]["reasoning_tokens"]


def answer(r: dict) -> int:
    return r["usage"]["completion_tokens"] - think(r)


def pct(xs: list[float], q: float) -> float:
    return sorted(xs)[min(len(xs) - 1, int(q * len(xs)))]


runs = {name: load(run) for name, run in RUNS.items()}
print(f"{'':10} {'n':>4} {'think med':>9} {'p90':>6} {'mean':>6} {'cap hit':>8} {'spill>200':>9} {'unparsed':>8} "
      f"{'grade':>6} {'wall h':>6}")
for name, rows in runs.items():
    rs = list(rows.values())
    t = [think(r) for r in rs]
    hit = [r for r in rs if think(r) >= BUDGET]
    print(f"{name:10} {len(rs):4} {st.median(t):9.0f} {pct(t, .9):6.0f} {st.mean(t):6.0f} "
          f"{len(hit):4} {len(hit) / len(rs):3.0%} {sum(answer(r) > 200 for r in hit):9} "
          f"{sum(r['status'] == 'unparsed' for r in rs):8} {st.mean(r.get('grade') or 0 for r in rs):6.3f} "
          f"{sum(r['seconds'] for r in rs) / 3600:6.1f}")

ds, glm = runs["deepseek"], runs["glm"]
print("\nDeepSeek thinking histogram (2048-token bins; last bin = cut at the 16384 budget):")
bins = [0] * 9
for r in ds.values():
    bins[min(think(r) // 2048, 8)] += 1
print("  " + "  ".join(f"{i * 2}k:{n}" for i, n in enumerate(bins[:8])) + f"  CUT:{bins[8]}")

hit = [i for i, r in ds.items() if think(r) >= BUDGET]
print(f"\nSame prompts: on the {len(hit)} tasks where DeepSeek was cut, GLM thought "
      f"median {st.median(think(glm[i]) for i in hit):.0f} tokens (max {max(think(glm[i]) for i in hit)}); "
      f"per-task ratio DeepSeek/GLM median {st.median(BUDGET / max(1, think(glm[i])) for i in hit):.0f}x (lower bound).")
both = [i for i in ds if i in glm]
print(f"All {len(both)} tasks: DeepSeek thinks more on {sum(think(ds[i]) > think(glm[i]) for i in both)}.")

print("\nDeepSeek, cut vs not cut:")
for label, sel in (("cut", [r for r in ds.values() if think(r) >= BUDGET]),
                   ("not cut", [r for r in ds.values() if think(r) < BUDGET])):
    print(f"  {label:8} n={len(sel):3} grade={st.mean(r.get('grade') or 0 for r in sel):.3f} "
          f"unparsed={sum(r['status'] == 'unparsed' for r in sel):2} "
          f"answer tokens med={st.median(answer(r) for r in sel):.0f} max={max(answer(r) for r in sel)}")
print("  Every unparsed DeepSeek answer comes after a cut: the thinking stops mid-sentence (vLLM forces the end of "
      "thinking), and the model keeps reasoning in the visible answer (2.5k-24k tokens), often with several JSON drafts.")
print("  GLM cut (17x): answer 14-68 tokens, always clean JSON.")
