#!/bin/bash
# Copy the judge's verdict out; the host parses and checks it.
mkdir -p /logs/verifier
if [ -s /judge/verdict.json ] && python3 -c 'import json; json.load(open("/judge/verdict.json"))' 2>/dev/null; then
  cp /judge/verdict.json /logs/verifier/verdict.json
  echo '{"verdict_written": 1}' > /logs/verifier/reward.json
else
  echo "no valid /judge/verdict.json"
  echo '{"verdict_written": 0}' > /logs/verifier/reward.json
fi
exit 0
