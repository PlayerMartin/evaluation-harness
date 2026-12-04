#!/usr/bin/env python3
"""Audit a recall-test results directory: scores, grading-rule edge cases, and model behaviour from the transcripts.

    python recall-test/audit_results.py recall-test/results-deepseek-v4.1-flash [--compare recall-test/results-glm-5.3-flash]
"""

import argparse
import collections
import glob
import json
import re
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import swebench_pro_recall as S  # noqa: E402

BOOKKEEPING = {
    "changelog": r"^changelogs/fragments/|(^|/)CHANGELOG|(^|/)changelog\.d/|/changelog/|^doc/changelog",
    "i18n/locale": r"(^|/)(i18n|locales?|translations?)/|\.po$",
    "lock/sum": r"(package-lock\.json|yarn\.lock|go\.sum|Cargo\.lock|poetry\.lock)$",
    "vendor": r"(^|/)vendor/|node_modules/",
    "generated": r"\.pb\.go$|_pb2\.py$|\.pb\.gw\.go$|_gen\.go$|zz_generated|\.gen\.",
}
FILES_OBJ = re.compile(r'\{\s*"files"\s*:\s*\[[^\]]*\]\s*\}')


def base(p):
    return p.rsplit("/", 1)[-1]


def load(d):
    d = Path(d)
    recs = [json.loads(l) for l in open(d / "default-problem_statement.jsonl") if l.strip()]
    by_id = {}
    for r in recs:  # last line wins, like the runner
        by_id[r["instance_id"]] = r
    trs = {}
    for p in glob.glob(str(d / "default-problem_statement.transcripts/*.json")):
        t = json.load(open(p))
        if t["instance_id"] not in trs or t["started_at"] > trs[t["instance_id"]]["started_at"]:
            trs[t["instance_id"]] = t
    tasks = {t["instance_id"]: t for t in json.load(open(d / "dataset-default.json"))}
    return recs, by_id, trs, tasks


def reasoning_tokens(r):
    return ((r.get("usage") or {}).get("completion_tokens_details") or {}).get("reasoning_tokens") or 0


def head(x):
    print(f"\n### {x}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--compare")
    a = ap.parse_args()
    recs, by_id, trs, tasks = load(a.dir)
    graded = {i: r for i, r in by_id.items() if r["status"] in ("graded", "unparsed")}
    G = list(graded.values())

    head("status / bookkeeping")
    print("jsonl lines", len(recs), "unique tasks", len(by_id), "statuses", collections.Counter(r["status"] for r in by_id.values()))
    print("graded without transcript:", sum(i not in trs for i in graded))
    print("tasks with >1 attempt:", sum(len(t["attempts"]) > 1 for t in trs.values()),
          [(S.short(i), [x.get("outcome", "")[:40] for x in t["attempts"]]) for i, t in trs.items() if len(t["attempts"]) > 1])
    print("finish_reason", collections.Counter(r.get("finish_reason") for r in G))

    head("headline")
    grades = [r["grade"] for r in G]
    print(f"mean grade {st.mean(grades):.4f}  micro recall {sum(len(r['recognized']) for r in G) / sum(len(r['gold_files']) for r in G):.4f}")
    print(f"full {sum(g == 1 for g in grades)} ({sum(g == 1 for g in grades) / len(G):.4f})  zero {sum(g == 0 for g in grades)} ({sum(g == 0 for g in grades) / len(G):.4f})")
    print(f"precision {st.mean(r.get('precision', 0) for r in G):.4f}  unparsed {sum(r['status'] == 'unparsed' for r in G)}  empty lists {sum(r['status'] == 'graded' and not r['predicted_files'] for r in G)}")
    npred = [len(r["predicted_files"]) for r in G]
    print(f"predicted/task mean {st.mean(npred):.2f} median {st.median(npred)} max {max(npred)}; gold/task mean {st.mean(len(r['gold_files']) for r in G):.2f}")
    br = collections.defaultdict(list)
    for r in G:
        br[r["repo"]].append(r["grade"])
    for k, v in sorted(br.items(), key=lambda kv: -st.mean(kv[1])):
        print(f"  {st.mean(v):.3f}  n={len(v):3d} full={sum(x == 1 for x in v):2d}  {k}")

    head("grading edge cases")
    eager = [(r["repo"], g, p) for r in G for g in r["recognized"] for p in r["predicted_files"] if p != g and p.endswith("/" + g)]
    print("credited only via path ending:", len(eager), eager[:8])
    shorter = [(r["repo"], g, p) for r in G for g in r["gold_files"] if g not in r["recognized"] for p in r["predicted_files"] if g.endswith("/" + p)]
    print("pred is a shorter tail of an unmatched gold file:", len(shorter), shorter[:8])
    other_dir = sum(1 for r in G for g in r["gold_files"] if g not in r["recognized"] for p in r["predicted_files"] if base(p) == base(g) and not g.endswith("/" + p))
    print("same basename, other dir (wrong location):", other_dir)
    pt = [p for r in G for p in r.get("predicted_test_files", [])]
    print("predicted test files (not counted):", len(pt), pt[:6])
    leak = []
    for i, r in graded.items():
        text = tasks[i]["problem_statement"]
        for g in r["gold_files"]:
            b = base(g)
            if len(b) > 4 and re.search(rf"(?<![\w\-/.]){re.escape(b)}(?![\w\-])", text):
                leak.append((S.short(i), g, g in r["recognized"]))
    print(f"gold basenames named in the issue (not skipped): {len(leak)} files in {len({x[0] for x in leak})} tasks, recognized {sum(x[2] for x in leak)}")

    head("unknowable gold")
    nt = nh = 0
    pre = []
    for i, r in graded.items():
        new = set(re.findall(r"^diff --git a/\S+ b/(\S+)\n(?:new file mode|similarity index)", tasks[i]["patch"], re.M))
        n = [g for g in r["gold_files"] if g in new]
        nt += len(n)
        nh += sum(g in r["recognized"] for g in n)
        m = [g for g in r["gold_files"] if g not in new]
        if m:
            pre.append(sum(g in r["recognized"] for g in m) / len(m))
    print(f"new/renamed-to gold files {nt}, found {nh}; grade over pre-existing only {st.mean(pre):.4f} ({len(pre)} tasks)")
    bk = [g for r in G for g in r["gold_files"] if any(re.search(p, g) for p in BOOKKEEPING.values())]
    bkh = [g for r in G for g in r["recognized"] if any(re.search(p, g) for p in BOOKKEEPING.values())]
    core = [sum(g in r["recognized"] for g in c) / len(c) for r in G
            if (c := [g for g in r["gold_files"] if not any(re.search(p, g) for p in BOOKKEEPING.values())])]
    print(f"bookkeeping gold files {len(bk)}, found {len(bkh)}; grade without them {st.mean(core):.4f} ({len(core)} tasks)")

    head("thinking and answers")
    rt = [reasoning_tokens(r) for r in G]
    at_budget = [r for r in G if reasoning_tokens(r) >= S.THINKING_BUDGET]
    print(f"reasoning tokens mean {st.mean(rt):.0f} median {st.median(rt)} max {max(rt)}; at budget {len(at_budget)} ({len(at_budget) / len(G):.1%}), their mean grade {st.mean(r['grade'] for r in at_budget):.3f} vs others {st.mean(r['grade'] for r in G if reasoning_tokens(r) < S.THINKING_BUDGET):.3f}")
    rows = sorted((reasoning_tokens(r), r["grade"]) for r in G)
    q = len(rows) // 4
    for k in range(4):
        part = rows[k * q:(k + 1) * q if k < 3 else None]
        print(f"  reasoning {part[0][0]:>5}-{part[-1][0]:>5}: mean grade {st.mean(g for _, g in part):.3f}")
    ans_tok = {i: ((r.get("usage") or {}).get("completion_tokens") or 0) - reasoning_tokens(r) for i, r in graded.items()}
    run = {i: v for i, v in ans_tok.items() if v > 1000}
    print(f"runaway answers (>1000 answer tokens): {len(run)}, all after budget hit: {all(reasoning_tokens(graded[i]) >= S.THINKING_BUDGET for i in run)}, max {max(ans_tok.values())}")
    print("  their status:", collections.Counter(graded[i]["status"] for i in run), " mean grade", round(st.mean(graded[i]["grade"] for i in run), 3) if run else "-")
    secs = [r["seconds"] for r in G]
    print(f"seconds/task mean {st.mean(secs):.0f} median {st.median(secs)} max {max(secs)}; completion tokens total {sum((r.get('usage') or {}).get('completion_tokens') or 0 for r in G):,}")
    not_bare = sum(not ((t["answer"] or "").strip().startswith("{") and (t["answer"] or "").strip().endswith("}")) for t in trs.values())
    print("answers not bare JSON:", not_bare)
    dropped = sum(1 for i, r in graded.items() for g in r["gold_files"] if g not in r["recognized"] and g in (trs[i]["thinking"] or ""))
    if_kept = st.mean((len(r["recognized"]) + sum(g not in r["recognized"] and g in (trs[i]["thinking"] or "") for g in r["gold_files"])) / len(r["gold_files"]) for i, r in graded.items())
    print(f"gold paths named in thinking but not answered: {dropped}; grade if answered {if_kept:.4f}")
    bk8 = collections.defaultdict(list)
    for r in G:
        bk8[min(len(r["predicted_files"]), 8)].append(r["grade"])
    print("grade by #predicted:", {k: (len(v), round(st.mean(v), 3)) for k, v in sorted(bk8.items())})
    top = collections.defaultdict(set)
    for t in tasks.values():
        for f in S.gold_files(t["patch"]):
            top[t["repo"]].add(f.split("/")[0])
    odd = collections.Counter((r["repo"].split("/")[1], p.split("/")[0]) for r in G for p in r["predicted_files"] if p.split("/")[0] not in top[r["repo"]])
    print("top-level dirs never in any gold patch of the repo:", odd.most_common(10))

    head("unparsed: recover with the last {\"files\": [...]} in the answer")
    gain = 0.0
    for i, r in graded.items():
        if r["status"] != "unparsed":
            continue
        c = trs[i]["answer"] or ""
        files = None
        for o in reversed(FILES_OBJ.findall(c)):
            try:
                files = [S.normalize(f) for f in json.loads(o)["files"]]
                break
            except ValueError:
                pass
        g = S.grade(r["gold_files"], files)["grade"] if files is not None else None
        gain += g or 0
        print(f"  {S.short(i):26} answer_chars={len(c):6} objs={len(FILES_OBJ.findall(c))} recovered={files is not None} grade={g}  tail={c.strip()[-70:]!r}")
    print(f"  mean grade after recovery: {(sum(grades) + gain) / len(G):.4f} (+{gain / len(G):.4f})")

    if a.compare:
        _, cb, _, _ = load(a.compare)
        head(f"head-to-head vs {Path(a.compare).name}")
        common = [i for i in graded if i in cb and cb[i]["status"] in ("graded", "unparsed")]
        d = [graded[i]["grade"] - cb[i]["grade"] for i in common]
        print(f"tasks {len(common)}: better {sum(x > 0 for x in d)}, worse {sum(x < 0 for x in d)}, same {sum(x == 0 for x in d)}; mean diff {st.mean(d):+.4f}")
        both0 = sum(graded[i]["grade"] == 0 and cb[i]["grade"] == 0 for i in common)
        print(f"zero for both {both0}; full for both {sum(graded[i]['grade'] == 1 and cb[i]['grade'] == 1 for i in common)}")
        cr = collections.defaultdict(list)
        for i in common:
            cr[graded[i]["repo"]].append((graded[i]["grade"], cb[i]["grade"]))
        for k, v in sorted(cr.items(), key=lambda kv: -st.mean(x for x, _ in kv[1])):
            print(f"  {st.mean(x for x, _ in v):.3f} | {st.mean(y for _, y in v):.3f}  {k}")


if __name__ == "__main__":
    main()
