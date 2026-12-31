param(
    [string]$NodeHome = (Join-Path $HOME '.link\node'),
    [string]$Python = 'python',
    [string]$ServiceName = 'LinkNode',
    [string]$NodeId,
    [string[]]$Agents = @(),
    [string]$Owner = 'owner',
    [string]$JoinLink
)

$ErrorActionPreference = 'Stop'
$config = Join-Path $NodeHome 'node.json'
$needsBootstrap = !(Test-Path $config -PathType Leaf)
if ($needsBootstrap -and [string]::IsNullOrWhiteSpace($NodeId)) {
    throw "找不到 $config。首次安装请同时提供 -NodeId 和可选的 -Agents，或先运行 link_node bootstrap。"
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
if ($LASTEXITCODE -ne 0) { throw '无法创建 Node 安装环境' }
$venvPython = Join-Path $release 'Scripts\python.exe'
& $venvPython -m pip install --no-index --find-links $PSScriptRoot link-node link-mcp
if ($LASTEXITCODE -ne 0) { throw 'Node 和 MCP 安装失败' }
& $venvPython -m pip check
if ($LASTEXITCODE -ne 0) { throw 'Node 依赖检查失败' }
$bootstrapArgs = @('-m', 'link_node', 'bootstrap', $NodeHome, $NodeId)
if ($needsBootstrap) {
    if ($Agents) { $bootstrapArgs += $Agents }
    $bootstrapArgs += @('--human', $Owner)
    if (![string]::IsNullOrWhiteSpace($JoinLink)) {
        $bootstrapArgs += @('--join', $JoinLink)
    }
    & $venvPython @bootstrapArgs
    if ($LASTEXITCODE -ne 0) { throw 'Node 首次初始化失败' }
}
# Use the logged-in user's desktop environment, with no console or stored password.
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$taskName = 'link-node'
$action = New-ScheduledTaskAction -Execute (Join-Path $release 'Scripts\pythonw.exe') -Argument ('-I -m link_node serve "{0}" --web 8787' -f $NodeHome)
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
$version = & $venvPython -I -c 'from link_node.version import NODE_VERSION; print(NODE_VERSION)'
if ($LASTEXITCODE -ne 0) { throw '无法读取待安装版本' }
Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Trigger $trigger -Settings $settings | Out-Null
Start-ScheduledTask -TaskName $taskName
$deadline = (Get-Date).AddSeconds(30)
do {
    if (Test-Path -LiteralPath (Join-Path $NodeHome 'console.url')) {
        & $venvPython -I -m link_node status $NodeHome --expect-version $version *> $null
        if ($LASTEXITCODE -eq 0) {
            Write-Host "Link Node $version 已启动，当前用户登录后自动运行。"
            Write-Host "打开本机控制台请执行 & '$venvPython' -I -m link_node console '$NodeHome'"
            exit 0
        }
    }
    Start-Sleep -Milliseconds 500
} while ((Get-Date) -lt $deadline)
throw "Node 未就绪。请检查计划任务 $taskName 及本机端口 8787。"
