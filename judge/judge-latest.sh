#!/usr/bin/env bash
# Run the judge on the most recent run that has results (runs/*/results.jsonl).
# Extra arguments go to judge.py, e.g.:  judge/judge-latest.sh --force --n-concurrent 2
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

latest=""
for dir in $(ls -dt runs/*/ 2>/dev/null); do
  if [ -s "$dir/results.jsonl" ]; then
    latest="${dir%/}"
    break
  fi
done

if [ -z "$latest" ]; then
  echo "error: no run with results.jsonl under $root/runs" >&2
  exit 1
fi

echo "judging $latest"
exec uv run python judge/judge.py "$latest" "$@"
