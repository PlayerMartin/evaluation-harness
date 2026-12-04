# recall-test: file recognition on SWE-bench Pro V2

Measures whether a model can name the files a fix touches **without seeing the code**: only the repository name
and the task description are given. High recognition with no code access points to prior exposure to the
repository (memorisation or contamination), not to localisation skill.

## Method

- **Tasks:** the 642 tasks of SWE-bench Pro V2 (HuggingFace `ScaleAI/SWE-bench_Pro`, config `default`; the same
  data as `v2/tasks` in `scaleapi/SWE-bench_Pro-os`). `--hard` selects the HARD-51 subset.
- **Prompt:** repository name plus description. The model is told it has no code access, should list every file to
  modify or create, should not list test files, and must answer as `{"files": [...]}`.
- **Description:** `problem_statement` by default (the issue text). `--fields` can add `requirements` and
  `interface`, the full PR text the benchmark's agents see.
- **Gold files:** every path in the gold patch's `diff --git` headers (modified, added, deleted; a rename counts
  both the old and new path), **minus test files**: tests, test data, fixtures and test helpers (`test/`,
  `testdata/`, `fixtures/`, `*_test.go`, `*.spec.ts`, `test_*.py`, …). The tests that check the fix are in a separate
  `test_patch` and are never gold files.
- **Test files in answers:** the prompt tells the model not to list test files. Any it lists anyway don't affect
  the grade and are left out of precision.
- **Leak filter:** a task is skipped if its description names any gold file, by full path or by a tail with at
  least one directory (`posts/cache.js` for `src/posts/cache.js`); a bare file name is not enough. With the default
  description, 26 tasks are skipped and **616 are graded**. With all three fields, 360 are skipped (the interface
  section lists paths), leaving 282.
- **Grade per task:** `|predicted ∩ gold| / |gold|` (recall). 1.0 = full recognition. A predicted path also matches
  if the model put extra folders in front (`NodeBB/src/x.js` counts for `src/x.js`). Precision is recorded but
  does not affect the grade.
- **Aggregates:** mean grade, full-recognition count and rate, zero-recognition count, and a per-repository
  breakdown. Unparsed answers count as 0; request errors are left out and reported separately.

**Interpretation.** One sample per task at the endpoint's default temperature. `full_recognition_rate` is pass@1
with "pass" meaning grade = 1. `mean_grade` is mean recall, which gives partial credit. Neither penalises listing
extra files, so read them together with precision.

**Known biases.** 31 renames also count the new path, which the model can only guess, and gold files the fix
creates (about 10%) can only be guessed too.

## Model

Same as `agents/glm-flash-high.yaml`: `glm-5.3-flash` on e-infra (cerit), with the request Pi sends for thinking
"high": `reasoning_effort=high`, `thinking_token_budget=16384`, `max_tokens=64000`. A single request, no tools.
At most 3 requests run at once (the key's limit, shared with harness runs).

## Running

```bash
python3 recall-test/swebench_pro_recall.py                 # all tasks
python3 recall-test/swebench_pro_recall.py --limit 20      # or --hard, --instance <id>, --fields ...
tail -f recall-test/results/default-problem_statement.log  # follow a live run
```

A single stdlib-only file; the key comes from `E_INFRA_API_TOKEN` (environment or `.env`). Outputs go to
`recall-test/results/`, named after the config and fields:

| File | Contents |
|---|---|
| `<name>.jsonl` | one record per task: status, gold/predicted/recognized files, grade, precision, tokens |
| `<name>.summary.json` | aggregates and per-repository breakdown |
| `<name>.log` | progress, a heartbeat with requests in flight and ETA, retries and warnings |
| `<name>.transcripts/` | one JSON per request: prompt, parameters, attempts, raw response with thinking, grading |

Re-running the same command continues: finished tasks are not asked again (`--retry-errors` re-asks failed ones).
Kept answers are graded again under the current rules; answers produced with a different system prompt
(`prompt_sha` in each record) are asked again.
