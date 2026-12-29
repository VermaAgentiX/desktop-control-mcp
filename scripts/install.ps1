<#
.SYNOPSIS
    Installs dependencies and validates Octopus Desktop Control MCP on Windows.
#>
param(
    [string]$PythonExe = "C:\Projects\Octopus v1.71\.venv\Scripts\python.exe"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot

if (-not (Test-Path $PythonExe)) {
    Write-Host "Specified Python venv not found at $PythonExe. Checking system python..." -ForegroundColor Yellow
    $VenvDir = Join-Path $ProjectRoot ".venv"
    if (-not (Test-Path $VenvDir)) {
        python -m venv $VenvDir
    }
    $PythonExe = Join-Path $VenvDir "Scripts\python.exe"
}

Write-Host "Using Python: $PythonExe" -ForegroundColor Cyan
& $PythonExe -m pip install --upgrade pip
& $PythonExe -m pip install -r (Join-Path $ProjectRoot "requirements.txt")

$EnvFile = Join-Path $ProjectRoot ".env"
$EnvExample = Join-Path $ProjectRoot ".env.example"
if (-not (Test-Path $EnvFile) -and (Test-Path $EnvExample)) {
    Copy-Item $EnvExample $EnvFile
    Write-Host "Created default .env from .env.example" -ForegroundColor Green
}

Write-Host "Running quick import & test verification..." -ForegroundColor Cyan
Set-Location $ProjectRoot
& $PythonExe -m pytest -q

Write-Host "Installation complete!" -ForegroundColor Green
