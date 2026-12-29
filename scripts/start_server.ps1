<#
.SYNOPSIS
    Starts the Octopus Desktop Control MCP server (stdio mode by default, or background test check).
#>
param(
    [string]$PythonExe = "C:\Projects\Octopus v1.71\.venv\Scripts\python.exe",
    [switch]$Background
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$ServerScript = Join-Path $ProjectRoot "desktop_mcp\server.py"
$PidFile = Join-Path $ProjectRoot "logs\desktop_mcp.pid"

New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot "logs") | Out-Null

$env:PYTHONPATH = $ProjectRoot
$env:PYTHONUNBUFFERED = "1"

if ($Background) {
    $proc = Start-Process -FilePath $PythonExe -ArgumentList @($ServerScript) -WorkingDirectory $ProjectRoot -PassThru -WindowStyle Hidden
    $proc.Id | Out-File -FilePath $PidFile -Encoding ascii -Force
    Write-Output "Started Octopus Desktop Control MCP in background (PID: $($proc.Id))"
} else {
    Set-Location $ProjectRoot
    & $PythonExe $ServerScript
}
