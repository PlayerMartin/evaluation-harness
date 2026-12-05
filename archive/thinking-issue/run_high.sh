#!/usr/bin/env bash
# Current evalharness setting: reasoning_effort=high + thinking_token_budget=16384 (Pi default for high), max_tokens 64000.
# Shows DeepSeek's thinking being cut at 16384 while GLM stays far below it, directly and inside Pi.
# Run: bash thinking-issue/run_high.sh   (~1 h, at most 3 requests in flight). Results: thinking-issue/out/*.txt
set -u
cd "$(dirname "$(readlink -f "$0")")/.."
D=thinking-issue/out; mkdir -p $D
run() { local name=$1; shift; echo "### $name: $*" | tee -a $D/$name.txt; "$@" 2>&1 | tee -a $D/$name.txt; }
run direct-baseline   uv run python thinking-issue/direct_probe.py --out $D/direct-baseline
run pi-agent-deepseek uv run python thinking-issue/pi_probe.py --agent agents/deepseek-flash-high.yaml --mode agent --out $D/pi-agent
run pi-agent-glm      uv run python thinking-issue/pi_probe.py --agent agents/glm-flash-high.yaml      --mode agent --out $D/pi-agent
echo "### all done"
