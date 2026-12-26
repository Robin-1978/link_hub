param(
    [string]$PackageDir = $PSScriptRoot,
    [string]$NodeHome = (Join-Path $HOME '.link\node'),
    [string]$Python = 'python',
    [string]$ServiceName = 'LinkNode',
    [switch]$Apply,
    [string]$TaskName,
    [string]$ScriptCopy
)

# Upgrades must not run inside the ACP/Node process tree. The first invocation
# only schedules this script in Task Scheduler and returns. The scheduled copy
# survives the Node restart, stages a complete venv, then switches the service
# and rolls back to its previous command if the new Node never becomes ready.
$ErrorActionPreference = 'Stop'

function Invoke-Checked([scriptblock]$Command, [string]$Failure) {
    & $Command
    if ($LASTEXITCODE -ne 0) { throw $Failure }
}

function Wait-NodeReady([int]$Seconds = 30) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        if ((Test-Path -LiteralPath (Join-Path $NodeHome 'node.lock')) -and
            (Test-Path -LiteralPath (Join-Path $NodeHome 'console.url'))) {
            return $true
        }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    return $false
}

function New-NodeRelease {
    $root = Join-Path $env:LOCALAPPDATA 'LinkNode\releases'
    $release = Join-Path $root ('node-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
    New-Item -ItemType Directory -Force -Path $release | Out-Null
    & $Python -m venv $release
    if ($LASTEXITCODE -ne 0) { throw '无法创建 Node 更新环境' }
    $venvPython = Join-Path $release 'Scripts\python.exe'
    & $venvPython -m pip install --no-index --find-links $PackageDir link-node
    if ($LASTEXITCODE -ne 0) { throw '无法安装 Node 更新包' }
    & $venvPython -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'Node 更新包依赖检查失败' }
    return (Join-Path $release 'Scripts\link_node.exe')
}

function Set-ServiceCommand([string]$Command) {
    & sc.exe config $ServiceName binPath= $Command | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "无法更新服务 $ServiceName 的启动命令" }
}

function Enable-ServiceRecovery {
    & sc.exe failure $ServiceName reset= 86400 actions= restart/5000/restart/10000/restart/30000 | Out-Null
    & sc.exe failureflag $ServiceName 1 | Out-Null
}

function Apply-Update {
    $service = Get-CimInstance Win32_Service -Filter "Name='$ServiceName'"
    if ($null -eq $service) {
        throw "找不到 Windows 服务 $ServiceName。首次安装请运行 install-node-windows.ps1"
    }
    if (!(Test-Path -LiteralPath (Join-Path $NodeHome 'node.json'))) {
        throw "找不到 Node 配置 $NodeHome\node.json"
    }
    $oldCommand = [string]$service.PathName
    $newExecutable = New-NodeRelease
    $newCommand = '"{0}" serve "{1}" --web 8787' -f $newExecutable, $NodeHome
    try {
        Enable-ServiceRecovery
        Set-ServiceCommand $newCommand
        Restart-Service -Name $ServiceName -Force
        if (Wait-NodeReady) {
            Write-Output "Link Node 已更新并恢复运行：$newExecutable"
            return
        }
        throw '新 Node 未在限定时间内就绪'
    } catch {
        Write-Warning "更新失败，正在恢复旧版本：$($_.Exception.Message)"
        try {
            Set-ServiceCommand $oldCommand
            Restart-Service -Name $ServiceName -Force
            if (!(Wait-NodeReady)) {
                Write-Warning '旧版本也没有就绪，请在本机检查服务日志'
            }
        } catch {
            Write-Warning "回退失败：$($_.Exception.Message)"
        }
        throw
    }
}

if ($Apply) {
    try {
        Apply-Update
    } finally {
        if ($TaskName) {
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
        }
        if ($ScriptCopy) {
            Remove-Item -LiteralPath $ScriptCopy -Force -ErrorAction SilentlyContinue
        }
    }
    exit 0
}

$task = 'LinkNode-Update-' + ([guid]::NewGuid().ToString('N'))
$copy = Join-Path $env:TEMP ($task + '.ps1')
Copy-Item -LiteralPath $PSCommandPath -Destination $copy -Force
$argument = '-NoProfile -ExecutionPolicy Bypass -File "{0}" -Apply -PackageDir "{1}" -NodeHome "{2}" -Python "{3}" -ServiceName "{4}" -TaskName "{5}" -ScriptCopy "{0}"' -f $copy, $PackageDir, $NodeHome, $Python, $ServiceName, $task
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $argument
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddSeconds(15)
Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Description 'Link Node staged update with health check and rollback' -Force | Out-Null
Start-ScheduledTask -TaskName $task
Write-Output "更新已交给独立 Windows 任务 $task。Node 会先保持在线，准备完成后才重启。"
