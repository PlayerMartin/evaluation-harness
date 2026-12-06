#!/usr/bin/env bash
# Run cleanup-docker.sh --images every 3 minutes, beside a run, so pulled task images don't fill the disk.
#
# Usage: scripts/cleanup-docker-loop.sh    (stop with Ctrl-C)
set -uo pipefail

cleanup="$(dirname "$0")/cleanup-docker.sh"
while true; do
  echo "$(date +%H:%M:%S) $(bash "$cleanup" --images | paste -sd ';' -)"
  sleep 180
done
