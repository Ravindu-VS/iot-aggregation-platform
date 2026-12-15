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

function Read-Settings {
    $settings = @{}
    Get-Content ".env" | Where-Object { $_ -match '^\w+=' } | ForEach-Object { $k, $v = $_ -split '=', 2; $settings[$k] = $v }
    $settings
}

function Test-PortFree([int]$Port) {
    if (Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue) { return $false }
    try {   # also fails for ports that Windows reserves
        $listener = New-Object System.Net.Sockets.TcpListener ([System.Net.IPAddress]::Loopback), $Port
        $listener.Start(); $listener.Stop()
        return $true
    } catch { return $false }
}

# A port that another program uses is replaced by the next free one, and .env remembers it
$ports = [ordered]@{
    HTTP_PORT = @('frontend', 8080); GRAFANA_PORT = @('grafana', 3000); PROMETHEUS_PORT = @('prometheus', 9090)
    ALERTMANAGER_PORT = @('alertmanager', 9093); RABBITMQ_UI_PORT = @('rabbitmq', 15672)
}
$settings = Read-Settings
$running = @(docker compose ps --services --status running)
foreach ($name in $ports.Keys) {
    $service, $port = $ports[$name]
    if ($settings[$name]) { $port = [int]$settings[$name] }
    if ($running -notcontains $service) {
        $wanted = $port
        while (-not (Test-PortFree $port)) { $port++ }
        if ($port -ne $wanted) {
            $lines = @(Get-Content ".env" | Where-Object { $_ -notlike "$name=*" }) + "$name=$port"
            [System.IO.File]::WriteAllLines((Join-Path (Get-Location) ".env"), [string[]]$lines)
            Write-Host "Port $wanted is in use by another program. $service uses $port instead." -ForegroundColor Yellow
        }
    }
    $settings[$name] = $port
}

docker compose up -d --build --wait --wait-timeout 300
if ($LASTEXITCODE -ne 0) {
    docker compose ps -a
    Write-Host "Something did not start. See: docker compose logs --tail 50" -ForegroundColor Yellow
    exit 1
}

Write-Host ""
Write-Host "Dashboard   http://localhost:$($settings['HTTP_PORT'])" -ForegroundColor Green
Write-Host "Grafana     http://localhost:$($settings['GRAFANA_PORT'])   user admin, password $($settings['GRAFANA_ADMIN_PASSWORD'])"
Write-Host "Prometheus  http://localhost:$($settings['PROMETHEUS_PORT'])"
Write-Host "Alerts      http://localhost:$($settings['ALERTMANAGER_PORT'])"
Write-Host "RabbitMQ    http://localhost:$($settings['RABBITMQ_UI_PORT'])  user $($settings['RABBITMQ_USER']), password $($settings['RABBITMQ_PASSWORD'])"
Write-Host ""
Write-Host "Stop with:  docker compose down"
