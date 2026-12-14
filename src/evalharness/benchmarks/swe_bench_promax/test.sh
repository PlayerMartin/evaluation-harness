#!/bin/bash
# PMX-8: upstream's run_single_patch, in a fresh container from the task image:
# https://huggingface.co/datasets/swe-bench-promax/SWE-Bench-ProMax/blob/e661ecbfd2286cd61016ca1a096b17e1d39a7629/src/evaluation/test_run.py#L243-L307
PATCH=/logs/artifacts/model.patch
VERIFIER=/logs/verifier
mkdir -p "$VERIFIER"
# Without a reward the attempt is an infrastructure error, never a grade of the wrong directory.
cd /testbed || exit 1
# No patch file: the collect hook failed, the agent's changes were lost.
[ -f "$PATCH" ] || { echo "No model.patch: the collect hook failed"; exit 1; }

if [ -s "$PATCH" ] && ! timeout 60 bash -c 'git apply -v "$1" || patch -p1 < "$1"' _ "$PATCH"; then
  echo "The agent's patch does not apply"
  echo 0 > "$VERIFIER/reward.txt"
  exit 0
fi

cp /tests/eval.sh /tmp/evaluate.sh
timeout 2400 bash /tmp/evaluate.sh > "$VERIFIER/eval_stdout.txt" 2> "$VERIFIER/eval_stderr.txt"
rc=$?
echo "eval script exit code: $rc"
bash /tests/grade.sh "$VERIFIER/eval_stdout.txt" "$VERIFIER/eval_stderr.txt" "$rc" > "$VERIFIER/reward.txt"
