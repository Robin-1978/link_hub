param(
    [string]$NodeHome,
    [string]$Python = 'python'
)

# Explicit upgrades never bootstrap a missing Node or create a new host.
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'install-node-windows.ps1') -Upgrade -NodeHome $NodeHome -Python $Python
