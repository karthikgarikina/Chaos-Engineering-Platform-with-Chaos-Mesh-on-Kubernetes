$ErrorActionPreference = "Stop"

Write-Host "Starting Chaos Engineering Platform via Docker Compose..." -ForegroundColor Cyan
docker compose up -d --build

Write-Host "Waiting for chaos-platform-runner to become healthy..." -ForegroundColor Cyan
$healthy = $false
for ($i = 1; $i -le 60; $i++) {
    $status = docker inspect -f '{{.State.Health.Status}}' chaos-platform-runner 2>$null
    Write-Host "  [$i] chaos-platform-runner health: $status"
    if ($status -eq "healthy") {
        $healthy = $true
        break
    }
    if ($status -eq "unhealthy") {
        docker logs --tail 60 chaos-platform-runner
        throw "chaos-platform-runner became unhealthy"
    }
    Start-Sleep -Seconds 10
}

if (-not $healthy) {
    docker logs --tail 60 chaos-platform-runner
    throw "Timed out waiting for chaos-platform-runner health"
}

Write-Host "Executing full verification & Chaos Mesh GameDay Workflow..." -ForegroundColor Cyan
docker exec chaos-platform-runner bash /workspace/scripts/verify-platform.sh
