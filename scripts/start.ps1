# Starts the whole platform on Windows. Creates .env with random passwords on the first run.
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot "..")

function New-Secret {
    $bytes = New-Object byte[] 16
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    -join ($bytes | ForEach-Object { $_.ToString('x2') })
}

# Through cmd: Windows PowerShell 5.1 treats a redirected warning as an error and would stop here
cmd /c 'docker info >nul 2>nul'
if ($LASTEXITCODE -ne 0) {
    Write-Host "Docker is not running. Start Docker Desktop, wait until it says 'Engine running', then run this again." -ForegroundColor Yellow
    exit 1
}

if (-not (Test-Path ".env")) {
    $lines = Get-Content ".env.example" | ForEach-Object {
        if ($_ -like '*=CHANGE_ME') { $_ -replace 'CHANGE_ME$', (New-Secret) } else { $_ }
    }
    # No byte-order mark: docker compose would read it as part of the first name
    [System.IO.File]::WriteAllLines((Join-Path (Get-Location) ".env"), $lines)
    Write-Host "Created .env with new passwords."
}

docker compose up -d --build --wait --wait-timeout 300
if ($LASTEXITCODE -ne 0) {
    docker compose ps -a
    Write-Host "Something did not start. See: docker compose logs --tail 50" -ForegroundColor Yellow
    exit 1
}

$settings = @{}
Get-Content ".env" | Where-Object { $_ -match '^\w+=' } | ForEach-Object { $k, $v = $_ -split '=', 2; $settings[$k] = $v }
Write-Host ""
Write-Host "Dashboard   http://localhost:$($settings['HTTP_PORT'])" -ForegroundColor Green
Write-Host "Grafana     http://localhost:3000   user admin, password $($settings['GRAFANA_ADMIN_PASSWORD'])"
Write-Host "Prometheus  http://localhost:9090"
Write-Host "Alerts      http://localhost:9093"
Write-Host "RabbitMQ    http://localhost:15672  user $($settings['RABBITMQ_USER']), password $($settings['RABBITMQ_PASSWORD'])"
Write-Host ""
Write-Host "Stop with:  docker compose down"
