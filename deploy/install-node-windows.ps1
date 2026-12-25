param(
    [string]$NodeHome = (Join-Path $HOME '.link\node'),
    [string]$Python = 'python',
    [string]$ServiceName = 'LinkNode'
)

$ErrorActionPreference = 'Stop'
$config = Join-Path $NodeHome 'node.json'
if (!(Test-Path $config -PathType Leaf)) {
    throw "Create $config first, or pass -NodeHome."
}

$root = Join-Path $env:LOCALAPPDATA 'LinkNode'
$release = Join-Path $root ('releases\node-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Force -Path $release | Out-Null
& $Python -m venv $release
$venvPython = Join-Path $release 'Scripts\python.exe'
& $venvPython -m pip install --no-index --find-links $PSScriptRoot link-node
& $venvPython -m pip check
$executable = Join-Path $release 'Scripts\link_node.exe'
$binPath = '"{0}" serve "{1}" --web 8787' -f $executable, $NodeHome

$credential = Get-Credential -Message '输入运行 Link Node 的 Windows 用户凭据。该用户需要拥有 Codex/OpenCode 登录状态。'
if (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue) {
    Stop-Service -Name $ServiceName -Force -ErrorAction SilentlyContinue
    & sc.exe delete $ServiceName | Out-Null
    Start-Sleep -Milliseconds 500
}
New-Service -Name $ServiceName -BinaryPathName $binPath -DisplayName 'Link Node' -Description 'Link Node local agent gateway' -StartupType Automatic -Credential $credential | Out-Null
Start-Service -Name $ServiceName
Write-Host "Link Node is running as $ServiceName for $NodeHome on localhost:8787."
