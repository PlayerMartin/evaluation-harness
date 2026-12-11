#!/bin/bash
# PMX-8: upstream's analyze_test_output on the eval script's output; prints the reward.
# https://huggingface.co/datasets/swe-bench-promax/SWE-Bench-ProMax/blob/e661ecbfd2286cd61016ca1a096b17e1d39a7629/src/evaluation/test_run.py#L225-L240
# Usage: grade.sh <stdout file> <stderr file> <exit code>
stdout_file=$1
stderr_file=$2
rc=$3
# Upstream searches stdout + "\n" + stderr, so stdout's marker wins.
combined=$(cat "$stdout_file"; echo; cat "$stderr_file")

if grep -aqF 'OMNIGRIL_TEST_PATCH_APPLY_FAILED=1' <<< "$combined"; then
  echo 0
  exit 0
fi

# Upstream's regex OMNIGRIL_EXIT_CODE=(\d+)\s*$ (multiline), first match.
marker=$(grep -aoE 'OMNIGRIL_EXIT_CODE=[0-9]+[[:space:]]*$' <<< "$combined" | head -n 1 | sed -E 's/^OMNIGRIL_EXIT_CODE=([0-9]+).*$/\1/')
if [ -n "$marker" ]; then
  if [ "$marker" -eq 0 ] && [ "$rc" -eq 0 ]; then echo 1; else echo 0; fi
  exit 0
fi
if [ "$rc" -eq 0 ]; then echo 1; else echo 0; fi
