# AIRA Local Python Desktop Automation Launcher (Windows PowerShell)
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $ScriptDir
$VenvDir = Join-Path $ScriptDir ".venv"

Write-Host "Setting up AIRA Local Python Automation Engine..." -ForegroundColor Cyan

if (-not (Test-Path $VenvDir)) {
    python -m venv $VenvDir
}

$PythonExe = Join-Path $VenvDir "Scripts\python.exe"
$PipExe = Join-Path $VenvDir "Scripts\pip.exe"

& $PipExe install --upgrade pip
& $PipExe install -r (Join-Path $ScriptDir "requirements.txt")
& $PythonExe -m playwright install chromium

if (-not $env:AIRA_AUTOMATION_PORT) {
    $env:AIRA_AUTOMATION_PORT = "8765"
}

Set-Location $RepoRoot

# Ensure local bridge secret exists with user-only permissions (auto-read by Node.js and Python)
& $PythonExe -c "from automation.config import load_or_create_local_bridge_secret; _, p = load_or_create_local_bridge_secret(); print('Local bridge secret ready:', p)"

Write-Host "Starting AIRA Desktop Automation on http://127.0.0.1:$($env:AIRA_AUTOMATION_PORT)" -ForegroundColor Green
& $PythonExe -m automation.server
