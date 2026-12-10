# Recall test (SWE-bench Pro V2, JS/TS)

Can the model name the files a fix touches from the repo name and task description alone, without the code? High
recall points to memorisation or contamination.

```bash
uv run python other/recall-test/recall_test.py [--fields problem_statement,requirements,interface]
```

- **Setup:** `setups/<SETUP>.yaml`, where `SETUP` is a constant in the script; the default is `swe-bench-pro-v2/glm-dev`. Tasks are
  the setup's split of the prepared dataset.
- **Grade:** `|predicted ∩ gold| / |gold|`. Gold files are the gold patch's files minus tests. Tasks whose
  description names a gold file are skipped.
- **Output:** `other/recall-test/results/<setup name>-<fields>/` holds `results.jsonl`, `summary.json` and
  `transcripts/`. A re-run continues and asks failed tasks again.
