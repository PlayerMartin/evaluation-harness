#!/bin/bash
# SGJ-6: runs in a fresh container from the task image, in its workdir (the repo, without .git as upstream's):
# apply the agent's patch, then upstream's test script, which copies in the PR's tests, runs them and writes the reward.
PATCH=/logs/artifacts/model.patch
# Without a reward the attempt is an infrastructure error, never a grade of the wrong directory.
[ -f package.json ] || { echo "Not started in the repo: $PWD"; exit 1; }

if [ -s "$PATCH" ] && ! git apply --verbose "$PATCH"; then
  echo "The agent's patch does not apply"
  mkdir -p /logs/verifier
  echo 0 > /logs/verifier/reward.txt
  exit 1
fi

exec bash /tests/upstream_test.sh
