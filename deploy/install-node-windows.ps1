param(
    [ValidateSet('auto','desktop','service')][string]$Mode = 'auto',
    [string]$NodeHome,
    [string]$NodeId,
    [string[]]$Agents,
    [string]$Owner = 'owner',
    [string]$Python = 'python',
    [switch]$Upgrade
)

$ErrorActionPreference = 'Stop'
$arguments = @('-I', (Join-Path $PSScriptRoot 'install_node.py'), '--mode', $Mode, '--owner', $Owner)
if ($NodeHome) { $arguments += @('--home', $NodeHome) }
if ($NodeId) { $arguments += @('--node-id', $NodeId) }
if ($Upgrade) { $arguments += '--upgrade' }
if ($Agents) { $arguments += @('--agents') + $Agents }
& $Python @arguments
if ($LASTEXITCODE -ne 0) { throw 'Link Node installation failed. See the messages above.' }
