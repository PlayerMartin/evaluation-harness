# DeepSeek thinking cut-offs: diagnosis

**Conclusion.** DeepSeek V4.1 Flash wasn't broken. It was cut off by **our own** thinking cap. Pi's budget for thinking
level `high` (and also `xhigh`/`max`, which Pi treats as `high`) is 16,384 tokens. It is sent as
`thinking_token_budget` because `endpoints/cerit.yaml` sets `thinking_budget_field`. vLLM on the e-infra server
enforces the cap. GLM at `high` needs a median of ~500 tokens, so the cap almost never touched it. DeepSeek at `high`
needs more than 16k on 40% of tasks. The two models therefore got unequal treatment from the same setting.
The issue appears **both with and without a harness**, but does different damage in each (§3). Moving both models to
`max` without a thinking budget gives them equal room. That moves the remaining risk to the `max_tokens=64000`
output limit, which DeepSeek hit once in 6 runs through Pi (§4).

## 1. Mechanism

| Step | Where |
|---|---|
| Agent `thinking: high` or `max` → Pi budget 16,384 (`DEFAULT_THINKING_BUDGETS.high`; `clampReasoning` maps `xhigh`/`max` to `high`) | Pi 1.5.2 `pi-ai/dist/api/simple-options.js` |
| `compat.thinkingTokenBudgetField` (from `cerit.yaml` `thinking_budget_field`) → request gets `thinking_token_budget: 16384` | `pi-ai/dist/api/openai-completions.js` L608-718; `src/evalharness/pi_dir.py:59` |
| vLLM forces the end of thinking at the budget, often mid-sentence (DeepSeek: 189/247 cuts) and the model must answer. `finish_reason` is a normal `stop`, not `length` | server |
| Without the field: no thinking cap at all, only `max_tokens` (64000, also ours, from `cerit.yaml`) | server |

Verified request bodies (logging proxy in `pi_probe.py`, Pi 1.5.2 → cerit): `high` sends
`{"max_completion_tokens":64000,"reasoning_effort":"high","thinking_token_budget":16384,"stream":true}`, the same
settings as the recall test (`max_tokens`/no stream aside). `max` without the field sends
`{"max_completion_tokens":64000,"reasoning_effort":"max"}`. The endpoint checks `reasoning_effort`: it allows
`none|minimal|low|medium|high|xhigh|max` for both models, and any other value gets a 400.

## 2. Evidence

**Recall test (616 graded tasks, `high` + 16k cap, direct, no harness)**: `analyze_recall.py`

| | think median | p90 | cut at cap | cut → kept reasoning in the answer (>200 tok) | unparsed | wall time |
|---|---|---|---|---|---|---|
| DeepSeek | 13,598 | 16,384 | **247 (40%)** | 15 | **12** (all after a cut) | 29.7 h |
| GLM | 567 | 3,746 | 17 (3%) | 0 | 1 (bare list, not a cut) | 4.8 h |

- Same prompts: on the 247 tasks where DeepSeek was cut, GLM's median was 793 tokens, so DeepSeek thought at least 21×
  more. DeepSeek thinks more on 588 of 616 tasks.
- The DeepSeek thinking histogram is flat from 0 to 16k, plus a spike of 247 at the cap. The cap truncates a long tail;
  it isn't an occasional outlier.
- After a cut: 234/247 answers start with the JSON. 15 keep reasoning in the visible answer (2.5k-24k tokens, several
  drafts, e.g. `{"files": [...]}\n\nWait need decide final...`). 12 of those 15 fail `parse_files`, which tries only
  first `{` .. last `}`. GLM after its 17 cuts: 14-68 answer tokens, always clean.
- DeepSeek cut vs not cut: mean grade 0.257 vs 0.297. This is confounded by task difficulty, but it points the same
  way: the cap hurt DeepSeek's score.

**Live probes on the same 8 tasks** (6 DeepSeek-unparsed + 2 cut-but-clean from the recall run): `summarize.py`

| mode | model | effort | budget | n | think median | max | cut at budget | ended at 64k | **failed** |
|---|---|---|---|---|---|---|---|---|---|
| direct | DeepSeek | high | 16384 | 8 | 16,384 | 16,384 | 5 | 0 | 0 |
| direct | GLM | high | 16384 | 8 | 493 | 1,085 | 0 | 0 | 0 |
| Pi agent | DeepSeek | high | 16384 | 8 | 16,384 | 16,384 | 6 | 0 | **2** |
| Pi agent | GLM | high | 16384 | 8 | 1,736 | 9,687 | 0 | 0 | 0 |
| direct | DeepSeek | max | none | 8 | 38,804 | 53,511 | - | 0 | 0 |
| direct | GLM | max | none | 8 | 38,886 | 56,992 | - | 0 | 0 |
| Pi agent | DeepSeek | max | none | 6* | 34,496 | **64,000** | - | **1** | **1** |
| Pi agent | GLM | max | none | 0* | | | | | |

*Stopped early because of run time. "failed": direct = reply ended at `max_tokens`; Pi agent = run ended with no
`answer.json`.

## 3. Direct vs harness

| | Without a harness (single request) | With Pi (`pi_probe.py --mode agent`, the evalharness `pi_dir.build` config) |
|---|---|---|
| Cap hit rate, DeepSeek `high` | 40% (recall), 5/8 (probe) | 6/8 (same order; GLM thinks ~3× more under Pi's coding prompt, still far below the cap) |
| What a cut does | Sometimes reasoning continues in the answer → unparsable (12/616) | Sometimes the answer comes as **text instead of a tool call** → Pi treats a reply with no tool call as done → **run ends** (2/8, `stopReason: stop`) |
| Visible to evalharness? | n/a | **No**: `pi_session.summarize` reports only `length` stops; a budget cut is a normal `stop` |
| GLM `high` | cut 3% | cut 0/8, all answered |

The cut is the same server mechanism in both. The harness turns a cosmetic problem (prose around the JSON) into a lost
trial. In a real trial a cut can also land between tool calls in a long run, and any reply that spills into text ends
the run.

## 4. `max`, no thinking budget (requested setting)

- **Equal room:** at `max` both models think about the same (median ~39k direct). GLM's low thinking at `high`
  comes from its effort setting, not from GLM needing less: the same task took 338 tokens at `high` and 44,677 at `max`.
- **Direct:** 16/16 clean, no cuts. The largest replies, 53.5k and 57.0k, came within 7-11k of the 64k limit.
- **Through Pi:** DeepSeek 5/6 answered (18.6k-44.4k). **1/6 thought through all 64,000 tokens**: `stopReason:
  length`, thinking only, so Pi ended the run (NodeBB-2657804c1, the same task that took 52.8k direct). The harness logs
  this (`output_limit_stops`), but the trial is lost. Expect it more often in long agent runs, where every reply gets
  another chance to overrun.
- **Cost:** per request DeepSeek takes 12-25 min and GLM 6-14 min at `max`, versus seconds for GLM at `high`. With
  3 parallel requests per key, full benchmark runs get much longer.
- **Not verified:** the endpoint *accepts* `max_tokens` up to 1,000,000 for both models, but it isn't known whether
  it generates past 64k (an earlier note says e-infra's proxy sets 64000). Check:
  `python3 thinking-issue/direct_probe.py --models deepseek-v4.1-flash --tasks 2657804c1 --effort max --budget none --max-tokens 200000`.
  If any reply reports more than 64000 completion tokens, the higher limit works.

## 5. Recommendations for `src/evalharness`

1. **Both agents at `thinking: max`** (`agents/glm-flash-max.yaml`, `agents/deepseek-flash-max.yaml`). Switching the
   level alone changes nothing about the cap: Pi still sends 16,384 for `max`.
2. **Remove `thinking_budget_field`** from both models in `endpoints/cerit.yaml`. This is the actual fix for the
   unequal cut-offs. Also update the agent YAML comments ("Pi caps the thinking ... at 16384").
3. **Raise `max_tokens`** in `cerit.yaml` (e.g. 131072+) if the check in §4 confirms the endpoint honors it. This is
   the only remedy for the 64k thinking-only stop. If it isn't honored, accept the risk and track it (point 4).
4. **Make cut-offs visible** in `pi_session.summarize`. Pi records `usage.reasoning` per reply, so count
   (a) replies with `reasoning >= budget` (budget cut, `stop`) and (b) runs whose last reply was text-only right after
   a cut. Report them per model next to `output_limit_stops`, so a run summary shows which model was truncated how
   often.
5. Recall test (if reused): drop the budget, set effort `max`, and make `parse_files` take the last valid
   `{"files": ...}` object instead of first `{` .. last `}`.

## 6. Scripts (run from repo root; key from `E_INFRA_API_TOKEN` or `.env`; ≤3 requests in flight)

| File | Purpose |
|---|---|
| `analyze_recall.py` | §2 recall-test statistics from the saved results (no requests) |
| `direct_probe.py` | No harness: replays recall prompts verbatim; `--models --tasks --effort --budget none --max-tokens --repeat` |
| `pi_probe.py` | Through Pi, configured by `evalharness.pi_dir.build`; logging proxy saves request bodies; `--agent --mode agent\|notools --thinking --no-budget` |
| `run_high.sh` | Reproduces the issue: `high` + 16k, direct and Pi, both models (~1 h) |
| `run_max.sh` | Requested setting: `max`, no budget, direct and Pi, both models (~2-3 h) |
| `summarize.py` | §2 probe table from `out/` |

Fastest manual trigger (~7 min): `python3 thinking-issue/direct_probe.py --tasks 2657804c1,9d25c18b,04998908b`.
DeepSeek shows `cut=YES`, GLM `think<1500`. Harness version: `uv run python thinking-issue/pi_probe.py --agent
agents/deepseek-flash-high.yaml --tasks 2657804c1,7b8bffd76,04998908b` and look for `answer.json=MISSING` (both NodeBB 2657804c1 and 7b8bffd76 lost
the answer in our run; it is stochastic, so use `--repeat 2`).
Raw data: `out/` (responses with thinking, Pi sessions, request bodies), `out/logs/`.

## 7. Caveats

- n=8 per cell (6 for Pi `max`; GLM through Pi at `max` was not run). Tasks were chosen *because* DeepSeek failed on
  them in the recall run, so the rates overstate the average. Run-to-run variance is large (DeepSeek, same prompt,
  `high`: 3.8k vs 13.3k).
- The Pi agent probe answers from memory with only the `write` tool. It tests reply mechanics, not task solving. The
  first version had bash with no sandbox: DeepSeek searched the host for the instance id and read the recall dataset
  with its gold patches. Those runs were deleted and are not in any table. Real trials run in Harbor's network-locked
  container.
- In one Pi `max` run, 2 replies failed with `429 max_parallel_requests` (limit 4; the probes use ≤3, so another
  client or a leftover server-side request was using the key). Pi retried and the run finished. This is unrelated to
  thinking.
