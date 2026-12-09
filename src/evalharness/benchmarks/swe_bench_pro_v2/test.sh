#!/bin/bash
# SBP-6: runs in a fresh container from the task image: apply the agent's patch, then the upstream test script.
PATCH=/logs/artifacts/model.patch

cd /app 2>/dev/null || cd /testbed || exit 1

# Same apply logic as upstream's PatchReplayAgent (a missing or empty patch applies nothing):
# https://github.com/scaleapi/SWE-bench_Pro-os/blob/66f92766bba642462d4bbe5479e83f91f9211862/v2/tooling/patch_replay.py
if [ -s "$PATCH" ]; then
  if ! { git apply --verbose "$PATCH" || git apply --3way "$PATCH" || patch --fuzz=3 -p1 -i "$PATCH"; }; then
    echo "The agent's patch does not apply"
    mkdir -p /logs/verifier
    echo 0 > /logs/verifier/reward.txt
    exit 1
  fi
fi

exec bash /tests/upstream_test.sh
