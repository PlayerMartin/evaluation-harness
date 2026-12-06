#!/usr/bin/env bash
# Remove Harbor's leftover Docker Compose containers and networks, which use up Docker's subnet pools.
#
# Usage: scripts/cleanup-docker.sh [--running]
#   default    remove stopped Harbor containers and every Harbor network nothing uses; safe during a run
#   --running  also stop and remove running Harbor containers; only when no run is active
set -euo pipefail

remove_running=false
case "${1:-}" in
  "") ;;
  --running) remove_running=true ;;
  *) echo "usage: $0 [--running]" >&2; exit 1 ;;
esac

# Harbor names its Compose projects "<trial_name>__env" (agent) and "<trial_name>__verifier__<x>" (verifier).
harbor_project='(__env|__verifier__.+)$'

container_status=exited
if $remove_running; then
  container_status=all
fi

containers=()
while read -r id project state; do
  [[ "$project" =~ $harbor_project ]] || continue
  if [[ "$container_status" == exited && "$state" == running ]]; then
    continue
  fi
  containers+=("$id")
done < <(docker ps -a --filter label=com.docker.compose.project \
  --format '{{.ID}} {{.Label "com.docker.compose.project"}} {{.State}}')

if ((${#containers[@]})); then
  docker rm --force "${containers[@]}" >/dev/null
fi
echo "removed ${#containers[@]} containers"

removed=0
in_use=0
while read -r name project; do
  [[ "$project" =~ $harbor_project ]] || continue
  # A network that a running attempt still uses cannot be removed; that is expected during a run.
  if docker network rm "$name" >/dev/null 2>&1; then
    removed=$((removed + 1))
  else
    in_use=$((in_use + 1))
  fi
done < <(docker network ls --filter label=com.docker.compose.project \
  --format '{{.Name}} {{.Label "com.docker.compose.project"}}')

echo "removed $removed networks, kept $in_use in use"
