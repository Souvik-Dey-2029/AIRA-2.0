<#
.SYNOPSIS
  Starts AIRA (Python FastAPI automation + Node/Vite backend) in the logged-in user's interactive Windows session.
.DESCRIPTION
  Run this script from a normal PowerShell terminal on the user's unlocked Windows 11 desktop.
  Do NOT run as SYSTEM or in Session 0.
#>
param(
    [switch]$NoWait
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

Write-Host "[AIRA] Project root: $ProjectRoot"
$CurrentSessionId = [System.Diagnostics.Process]::GetCurrentProcess().SessionId
Write-Host "[AIRA] User: $(whoami) | SessionId: $CurrentSessionId"
if ($CurrentSessionId -eq 0) {
    throw "Refusing to start AIRA in Session 0 (non-interactive service session). Run from an interactive user desktop."
}

# 1. Verify Python (prefer automation\.venv, then .venv, then py)
$PyCmd = if (Test-Path "$ProjectRoot\automation\.venv\Scripts\python.exe") {
    "$ProjectRoot\automation\.venv\Scripts\python.exe"
} elseif (Test-Path "$ProjectRoot\.venv\Scripts\python.exe") {
    "$ProjectRoot\.venv\Scripts\python.exe"
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    "py"
} else {
    throw "Python not found."
}
Write-Host "[AIRA] Python: $PyCmd"

# 2. Verify .env without printing secrets
if (!(Test-Path "$ProjectRoot\.env")) {
    Write-Warning "[AIRA] .env file not found. Ensure GEMINI_API_KEY is set."
} else {
    $hasKey = Select-String -Path "$ProjectRoot\.env" -Pattern "^GEMINI_API_KEY=.+" -Quiet
    Write-Host "[AIRA] .env present (GEMINI_API_KEY configured: $hasKey)"
}

# 3. Logs directory
$LogDir = Join-Path $ProjectRoot "logs"
if (!(Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }
$PyLog = Join-Path $LogDir "automation_server.log"
$PyErr = Join-Path $LogDir "automation_server.err.log"
$NodeLog = Join-Path $LogDir "aira_node.log"
$NodeErr = Join-Path $LogDir "aira_node.err.log"

# 4. Start Python automation server (if not already listening on 8765)
$PyProc = $null
$PyListening = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
if ($PyListening) {
    Write-Host "[AIRA] Python automation server already listening on port 8765 (skipping duplicate start)."
} else {
    Write-Host "[AIRA] Starting Python automation server on http://127.0.0.1:8765 ..."
    $PyProc = Start-Process -FilePath $PyCmd -ArgumentList "-m", "automation.server" -WorkingDirectory $ProjectRoot -RedirectStandardOutput $PyLog -RedirectStandardError $PyErr -PassThru -WindowStyle Hidden
    Write-Host "[AIRA] Python PID: $($PyProc.Id) (logs: $PyLog)"
}

# 5. Start AIRA Node/Vite server (if not already listening on 3000)
$NodeProc = $null
$NodeListening = Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue
if ($NodeListening) {
    Write-Host "[AIRA] AIRA Node/Vite server already listening on port 3000 (skipping duplicate start)."
} else {
    Write-Host "[AIRA] Starting AIRA Node/Vite server on http://127.0.0.1:3000 ..."
    $NodeProc = Start-Process -FilePath "npm.cmd" -ArgumentList "run", "dev" -WorkingDirectory $ProjectRoot -RedirectStandardOutput $NodeLog -RedirectStandardError $NodeErr -PassThru -WindowStyle Hidden
    Write-Host "[AIRA] Node PID: $($NodeProc.Id) (logs: $NodeLog)"
}

$StartedPids = @{
    python_pid = if ($PyProc) { $PyProc.Id } else { $null }
    node_pid   = if ($NodeProc) { $NodeProc.Id } else { $null }
}
$StartedPids | ConvertTo-Json | Set-Content -Path (Join-Path $LogDir "aira_pids.json") -Encoding UTF8

# 6. Health checks
Start-Sleep -Seconds 3
try {
    $pyHealth = Invoke-RestMethod -Uri "http://127.0.0.1:8765/health" -TimeoutSec 5
    Write-Host "[AIRA] Python /health: $($pyHealth | ConvertTo-Json -Compress)"
} catch {
    Write-Warning "[AIRA] Python /health check failed: $_"
}

try {
    $nodeHealth = Invoke-WebRequest -Uri "http://127.0.0.1:3000" -UseBasicParsing -TimeoutSec 5
    Write-Host "[AIRA] Node HTTP status: $($nodeHealth.StatusCode)"
} catch {
    Write-Warning "[AIRA] Node health check failed: $_"
}

Write-Host "[AIRA] Open http://127.0.0.1:3000 in your browser. Press Ctrl+C to stop both services."

if (-not $NoWait) {
    try {
        while (($null -eq $PyProc -or -not $PyProc.HasExited) -and ($null -eq $NodeProc -or -not $NodeProc.HasExited)) {
            Start-Sleep -Seconds 2
        }
    } finally {
        Write-Host "`n[AIRA] Shutting down..."
        if ($NodeProc -and -not $NodeProc.HasExited) { Stop-Process -Id $NodeProc.Id -Force -ErrorAction SilentlyContinue }
        if ($PyProc -and -not $PyProc.HasExited) { Stop-Process -Id $PyProc.Id -Force -ErrorAction SilentlyContinue }
        Write-Host "[AIRA] Stopped."
    }
}
