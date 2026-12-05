#!/bin/bash

PATCH=/logs/artifacts/model.patch
REWARD=/logs/verifier/reward.txt

fail() {
  echo "$1"
  echo 0 > "$REWARD"
  exit "$2"
}

mkdir -p /logs/verifier

if [ -d /app ]; then
  cd /app
elif [ -d /testbed ]; then
  cd /testbed
else
  fail "ERROR: Neither /app nor /testbed exists" 1
fi

echo "patch bytes: $(wc -c < "$PATCH" 2>/dev/null || echo missing)"

# Apply changes. Inspired by:
# https://github.com/scaleapi/SWE-bench_Pro-os/blob/main/v2/tooling/patch_replay.py
if [ -s "$PATCH" ]; then
  git apply --verbose "$PATCH" \
    || git apply --3way "$PATCH" \
    || patch --fuzz=3 -p1 -i "$PATCH"
fi

git --no-pager diff --stat | tail -n 40
echo ---
git status --short | wc -l

exec bash /tests/upstream_test.sh
