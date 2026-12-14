$ErrorActionPreference = 'Stop'

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $RootDir 'backend'
$FrontendDir = Join-Path $RootDir 'web-app'
$FrontendEnvLocal = Join-Path $FrontendDir '.env.local'
$StateDir = Join-Path $env:TEMP 'receiptiq-public'
$PidFile = Join-Path $StateDir 'pids.json'

New-Item -ItemType Directory -Path $StateDir -Force | Out-Null

function Resolve-Cloudflared {
    $cmd = Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        'C:\Program Files (x86)\cloudflared\cloudflared.exe',
        'C:\Program Files\cloudflared\cloudflared.exe'
    )
    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) { return $candidate }
    }
    throw 'cloudflared is not installed. Run: winget install --id Cloudflare.cloudflared'
}

function Wait-TunnelUrl {
    param(
        [Parameter(Mandatory = $true)][string]$LogPath,
        [Parameter(Mandatory = $true)][System.Diagnostics.Process]$Process,
        [int]$TimeoutSeconds = 45
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $pattern = 'https://[a-z0-9-]+\.trycloudflare\.com'
    while ((Get-Date) -lt $deadline) {
        if ($Process.HasExited) {
            $errText = if (Test-Path $LogPath) { Get-Content $LogPath -Raw } else { '' }
            throw "cloudflared exited unexpectedly: $errText"
        }
        if (Test-Path $LogPath) {
            $content = Get-Content $LogPath -Raw -ErrorAction SilentlyContinue
            if ($content -match $pattern) {
                return $Matches[0]
            }
        }
        Start-Sleep -Milliseconds 500
    }
    throw "Timed out waiting for Cloudflare Quick Tunnel URL in $LogPath"
}

function Wait-HttpReady {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [int]$TimeoutSeconds = 30
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 500) {
                return $true
            }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }
    return $false
}

function Assert-CloudflareReachable {
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        try {
            $addrs = [System.Net.Dns]::GetHostAddresses('api.trycloudflare.com')
            if ($addrs -and $addrs.Count -gt 0) {
                return
            }
        } catch {
            if ($attempt -lt 3) {
                Start-Sleep -Seconds 2
            }
        }
    }
    throw "Cannot resolve 'api.trycloudflare.com' (no internet connection or DNS blocked). Connect to the internet (or set DNS to 1.1.1.1 / 8.8.8.8) and retry."
}

$cloudflaredExe = Resolve-Cloudflared
$pythonCmd = (Get-Command python -ErrorAction Stop).Source
$npmCmd = (Get-Command npm.cmd -ErrorAction Stop).Source

if (-not (Test-Path (Join-Path $FrontendDir 'node_modules'))) {
    throw "Missing web-app\node_modules. Run 'npm install' inside web-app first."
}

Assert-CloudflareReachable

$startedProcesses = @()
$hadOriginalEnvLocal = Test-Path $FrontendEnvLocal
$originalEnvLocalContent = if ($hadOriginalEnvLocal) { Get-Content $FrontendEnvLocal -Raw } else { $null }

# Clean up any leftover listeners on 8001 / 5173 or stale cloudflared processes from an earlier run
foreach ($port in @(8001, 5173)) {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
}
Start-Sleep -Milliseconds 300

try {
    Write-Host 'Starting Cloudflare Quick Tunnel for backend (http://127.0.0.1:8001)...' -ForegroundColor Cyan
    $backendTunnelOut = Join-Path $StateDir 'backend-tunnel.out.log'
    $backendTunnelErr = Join-Path $StateDir 'backend-tunnel.err.log'
    Remove-Item $backendTunnelOut, $backendTunnelErr -ErrorAction SilentlyContinue
    $backendTunnelProc = Start-Process -FilePath $cloudflaredExe `
        -ArgumentList @('tunnel', '--no-autoupdate', '--url', 'http://127.0.0.1:8001') `
        -RedirectStandardOutput $backendTunnelOut `
        -RedirectStandardError $backendTunnelErr `
        -WindowStyle Hidden `
        -PassThru
    $startedProcesses += $backendTunnelProc
    $backendPublicUrl = Wait-TunnelUrl -LogPath $backendTunnelErr -Process $backendTunnelProc

    Write-Host 'Starting Cloudflare Quick Tunnel for frontend (http://127.0.0.1:5173)...' -ForegroundColor Cyan
    $frontendTunnelOut = Join-Path $StateDir 'frontend-tunnel.out.log'
    $frontendTunnelErr = Join-Path $StateDir 'frontend-tunnel.err.log'
    Remove-Item $frontendTunnelOut, $frontendTunnelErr -ErrorAction SilentlyContinue
    $frontendTunnelProc = Start-Process -FilePath $cloudflaredExe `
        -ArgumentList @('tunnel', '--no-autoupdate', '--url', 'http://127.0.0.1:5173') `
        -RedirectStandardOutput $frontendTunnelOut `
        -RedirectStandardError $frontendTunnelErr `
        -WindowStyle Hidden `
        -PassThru
    $startedProcesses += $frontendTunnelProc
    $frontendPublicUrl = Wait-TunnelUrl -LogPath $frontendTunnelErr -Process $frontendTunnelProc

    # Configure frontend API URL to point to the backend public tunnel (UTF-8 without BOM for Vite)
    [System.IO.File]::WriteAllText(
        $FrontendEnvLocal,
        "VITE_API_BASE_URL=$backendPublicUrl/api/v1`n",
        (New-Object System.Text.UTF8Encoding($false))
    )

    # Configure backend CORS to allow localhost + exact frontend public tunnel origin
    $env:CORS_ORIGINS = "http://127.0.0.1:5173,http://localhost:5173,http://localhost:3000,$frontendPublicUrl"

    Write-Host 'Starting FastAPI backend on http://127.0.0.1:8001...' -ForegroundColor Cyan
    $backendOut = Join-Path $StateDir 'backend.out.log'
    $backendErr = Join-Path $StateDir 'backend.err.log'
    $backendProc = Start-Process -FilePath $pythonCmd `
        -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8001') `
        -WorkingDirectory $BackendDir `
        -RedirectStandardOutput $backendOut `
        -RedirectStandardError $backendErr `
        -WindowStyle Hidden `
        -PassThru
    $startedProcesses += $backendProc

    Write-Host 'Starting Vite frontend on http://127.0.0.1:5173...' -ForegroundColor Cyan
    $frontendOut = Join-Path $StateDir 'frontend.out.log'
    $frontendErr = Join-Path $StateDir 'frontend.err.log'
    $frontendProc = Start-Process -FilePath $npmCmd `
        -ArgumentList @('run', 'dev', '--', '--host', '127.0.0.1', '--port', '5173') `
        -WorkingDirectory $FrontendDir `
        -RedirectStandardOutput $frontendOut `
        -RedirectStandardError $frontendErr `
        -WindowStyle Hidden `
        -PassThru
    $startedProcesses += $frontendProc

    if (-not (Wait-HttpReady -Url 'http://127.0.0.1:8001/health' -TimeoutSeconds 30)) {
        throw "Backend failed to start on port 8001. Check $backendErr"
    }
    if (-not (Wait-HttpReady -Url 'http://127.0.0.1:5173' -TimeoutSeconds 30)) {
        throw "Frontend failed to start on port 5173. Check $frontendErr"
    }

    @{
        pids = @($startedProcesses | ForEach-Object { $_.Id })
        backend_public_url = $backendPublicUrl
        frontend_public_url = $frontendPublicUrl
    } | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

    Write-Host ''
    Write-Host '============================================================' -ForegroundColor Green
    Write-Host ' ReceiptIQ Public & Local Access Ready' -ForegroundColor Green
    Write-Host '============================================================' -ForegroundColor Green
    Write-Host " Public Frontend URL : $frontendPublicUrl" -ForegroundColor Yellow
    Write-Host " Public Backend URL  : $backendPublicUrl" -ForegroundColor Yellow
    Write-Host ' Local Frontend URL  : http://localhost:5173'
    Write-Host ' Local Backend URL   : http://localhost:8001'
    Write-Host '============================================================' -ForegroundColor Green
    Write-Host 'Press Ctrl+C to stop all services and tunnels (or run .\stop-public.ps1).' -ForegroundColor Gray

    while ($true) {
        foreach ($proc in $startedProcesses) {
            if ($proc.HasExited) {
                throw "Process $($proc.Id) exited unexpectedly."
            }
        }
        Start-Sleep -Seconds 2
    }
} finally {
    Write-Host 'Stopping ReceiptIQ services and tunnels...' -ForegroundColor Yellow
    foreach ($proc in $startedProcesses) {
        if ($proc -and -not $proc.HasExited) {
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        }
    }
    if ($hadOriginalEnvLocal) {
        $originalEnvLocalContent | Set-Content -Path $FrontendEnvLocal -Encoding UTF8
    } elseif (Test-Path $FrontendEnvLocal) {
        Remove-Item -Path $FrontendEnvLocal -Force -ErrorAction SilentlyContinue
    }
    Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
}
