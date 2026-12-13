$ErrorActionPreference = 'SilentlyContinue'

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$FrontendEnvLocal = Join-Path $RootDir 'web-app\.env.local'
$PidFile = Join-Path $env:TEMP 'receiptiq-public\pids.json'

if (Test-Path $PidFile) {
    $data = Get-Content $PidFile -Raw | ConvertFrom-Json
    foreach ($procId in $data.pids) {
        Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}

# Also clean up any stray cloudflared/uvicorn/vite listeners on 8001 or 5173
Get-Process -Name cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
foreach ($port in @(8001, 5173)) {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
}

if (Test-Path $FrontendEnvLocal) {
    Remove-Item $FrontendEnvLocal -Force -ErrorAction SilentlyContinue
}

Write-Host 'Stopped ReceiptIQ public tunnels and local servers.' -ForegroundColor Green
