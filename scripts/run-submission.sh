#!/usr/bin/env bash
set -euo pipefail

echo "Starting Chaos Engineering Platform via Docker Compose..."
docker compose up -d --build

echo "Waiting for chaos-platform-runner to become healthy..."
for i in $(seq 1 60); do
  STATUS=$(docker inspect -f '{{.State.Health.Status}}' chaos-platform-runner 2>/dev/null || echo "starting")
  echo "  [${i}] chaos-platform-runner health: ${STATUS}"
  if [[ "${STATUS}" == "healthy" ]]; then
    break
  fi
  if [[ "${STATUS}" == "unhealthy" ]]; then
    docker logs --tail 50 chaos-platform-runner
    exit 1
  fi
  sleep 10
done

echo "Executing full verification & Chaos Mesh GameDay Workflow..."
docker exec chaos-platform-runner bash /workspace/scripts/verify-platform.sh
