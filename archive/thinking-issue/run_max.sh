#!/usr/bin/env bash
# Highest reasoning level, no thinking cap: reasoning_effort=max, no thinking_token_budget, max_tokens 64000 (cerit.yaml).
# Does either model now run into the 64000 output limit (finish=length; in Pi a thinking-only reply ends the run)?
# Run: bash thinking-issue/run_max.sh   (1-2 h, at most 3 requests in flight). Results: thinking-issue/out/max-*.txt
set -u
cd "$(dirname "$(readlink -f "$0")")/.."
D=thinking-issue/out; mkdir -p $D
run() { local name=$1; shift; echo "### $name: $*" | tee -a $D/$name.txt; "$@" 2>&1 | tee -a $D/$name.txt; }
run max-direct uv run python thinking-issue/direct_probe.py --effort max --budget none --out $D/max-direct
run max-pi-agent-deepseek uv run python thinking-issue/pi_probe.py --agent agents/deepseek-flash-max.yaml --no-budget --mode agent --out $D/max-pi-agent
run max-pi-agent-glm      uv run python thinking-issue/pi_probe.py --agent agents/glm-flash-max.yaml      --no-budget --mode agent --out $D/max-pi-agent
echo "### all done"
