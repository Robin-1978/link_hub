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
Remove-Item -LiteralPath (Join-Path $NodeHome 'console.url') -Force -ErrorAction SilentlyContinue
Start-Service -Name $ServiceName
function Wait-NodeReady([int]$Seconds = 30) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        if ((Test-Path -LiteralPath (Join-Path $NodeHome 'node.lock')) -and
            (Test-Path -LiteralPath (Join-Path $NodeHome 'node.sock'))) {
            $urlFile = Join-Path $NodeHome 'console.url'
            if (Test-Path -LiteralPath $urlFile) {
                try {
                    $url = (Get-Content -LiteralPath $urlFile -Raw).Trim()
                    $response = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3
                    if ($response.StatusCode -eq 200) { return $true }
                } catch {
                    # Keep waiting while the service finishes binding the console.
                }
            }
        }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    return $false
}
if (!(Wait-NodeReady)) {
    Stop-Service -Name $ServiceName -Force -ErrorAction SilentlyContinue
    throw 'Link Node 服务未在限定时间内就绪，请检查 Windows 事件日志和 Node 配置'
}
Write-Host "Link Node is running as $ServiceName for $NodeHome on localhost:8787."
