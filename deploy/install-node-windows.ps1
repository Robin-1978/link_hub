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

# Never let an ACP/Node child stop the service that owns it. Existing installs
# are handed to a detached Task Scheduler job, which survives the Node restart.
if (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue) {
    $updater = Join-Path $PSScriptRoot 'update-node-windows.ps1'
    if (!(Test-Path -LiteralPath $updater)) {
        throw "找不到安全更新脚本 $updater"
    }
    & $updater -PackageDir $PSScriptRoot -NodeHome $NodeHome -Python $Python -ServiceName $ServiceName
    exit $LASTEXITCODE
}
$existingTaskName = @('link-node', 'LinkNode', 'Link Node') |
    ForEach-Object {
        if (Get-ScheduledTask -TaskName $_ -ErrorAction SilentlyContinue) { $_ }
    } | Select-Object -First 1
if ($existingTaskName) {
    $updater = Join-Path $PSScriptRoot 'update-node-windows.ps1'
    if (!(Test-Path -LiteralPath $updater)) {
        throw "找不到安全更新脚本 $updater"
    }
    & $updater -PackageDir $PSScriptRoot -NodeHome $NodeHome -Python $Python -ServiceName $ServiceName -NodeTaskName $existingTaskName
    exit $LASTEXITCODE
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

function Enable-ServiceRecovery {
    # A process crash should recover the transport. A deliberate stop still
    # stays stopped, so an ACP command cannot create an endless restart loop.
    & sc.exe failure $ServiceName reset= 86400 actions= restart/5000/restart/10000/restart/30000 | Out-Null
    & sc.exe failureflag $ServiceName 1 | Out-Null
}

$credential = Get-Credential -Message '输入运行 Link Node 的 Windows 用户凭据。该用户需要拥有 Codex/OpenCode 登录状态。'
New-Service -Name $ServiceName -BinaryPathName $binPath -DisplayName 'Link Node' -Description 'Link Node local agent gateway' -StartupType Automatic -Credential $credential | Out-Null
Enable-ServiceRecovery
Start-Service -Name $ServiceName
Write-Host "Link Node is running as $ServiceName for $NodeHome on localhost:8787."
