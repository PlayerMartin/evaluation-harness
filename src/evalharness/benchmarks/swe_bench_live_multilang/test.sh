#!/bin/bash
# SBL-7: upstream's evaluate_instance, in a fresh container from the task image:
# https://github.com/microsoft/SWE-bench-Live/blob/f04ca5c17493fea076b3ae0eee7d21916c074bda/evaluation/evaluation.py#L154-L189
PATCH=/logs/artifacts/model.patch
mkdir -p /logs/verifier

# No patch file: the collect hook failed, the agent's changes were lost. No reward, an infrastructure error.
[ -f "$PATCH" ] || { echo "No model.patch: the collect hook failed"; exit 1; }

# Upstream skips an empty patch: unresolved.
# https://github.com/microsoft/SWE-bench-Live/blob/f04ca5c17493fea076b3ae0eee7d21916c074bda/evaluation/evaluation.py#L274-L277
if ! grep -q '[^[:space:]]' "$PATCH"; then
  echo "The agent's patch is empty"
  echo 0 > /logs/verifier/reward.txt
  exit 0
fi

cd /testbed || exit 1
# Test patch first; rejected hunks are dropped and exit codes ignored, as upstream's apply_patch:
# https://github.com/microsoft/RepoLaunch/blob/c4b623d930f3728e5338664bb634021b98492cbf/launch/core/platforms/linux.py#L203-L222
git apply --reject --whitespace=nowarn /tests/test.patch
git apply --reject --whitespace=nowarn "$PATCH"

# Interactive bash in a terminal (`script`), as upstream: tools print differently without one, breaking test ids:
# https://github.com/microsoft/RepoLaunch/blob/c4b623d930f3728e5338664bb634021b98492cbf/launch/core/platforms/linux.py#L245-L257
script -qec "bash -i /tests/run_tests.sh" /dev/null

exec python3 /tests/grade.py
