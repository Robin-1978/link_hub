param(
    [string]$PackageDir = $PSScriptRoot,
    [string]$NodeHome = (Join-Path $HOME '.link\node'),
    [string]$Python = 'python',
    [string]$ServiceName = 'LinkNode',
    [string]$NodeTaskName = 'link-node',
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
            (Test-Path -LiteralPath (Join-Path $NodeHome 'node.sock'))) {
            $urlFile = Join-Path $NodeHome 'console.url'
            if (Test-Path -LiteralPath $urlFile) {
                try {
                    $url = (Get-Content -LiteralPath $urlFile -Raw).Trim()
                    $response = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3
                    if ($response.StatusCode -eq 200) { return $true }
                } catch {
                    # The service may have created its socket before the web
                    # console finished binding. Keep waiting until the deadline.
                }
            }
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
    $wheel = Get-ChildItem -LiteralPath $PackageDir -Filter 'link_node-*.whl' -File -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($wheel) {
        & $venvPython -m pip install --no-index --find-links $PackageDir link-node link-mcp | Out-Host
    } elseif (Test-Path -LiteralPath (Join-Path $PackageDir 'link_node\pyproject.toml')) {
        # The new venv needs both components and their dependencies.
        & $venvPython -m pip install (Join-Path $PackageDir 'link_node') (Join-Path $PackageDir 'link_mcp') | Out-Host
    } else {
        throw "在 $PackageDir 中找不到 link_node wheel 或源代码"
    }
    if ($LASTEXITCODE -ne 0) { throw '无法安装 Node 更新包' }
    & $venvPython -m pip check | Out-Host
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

function Get-NodeTask {
    foreach ($name in @($NodeTaskName, 'LinkNode', 'Link Node') | Select-Object -Unique) {
        if ([string]::IsNullOrWhiteSpace($name)) { continue }
        $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        if ($task) { return $task }
    }
    return $null
}

function Set-NodeTaskCommand($Task, [string]$Executable, [string]$Arguments) {
    $action = New-ScheduledTaskAction -Execute $Executable -Argument $Arguments
    Set-ScheduledTask -TaskName $Task.TaskName -Action $action | Out-Null
}

function Apply-Update {
    $service = Get-CimInstance Win32_Service -Filter "Name='$ServiceName'"
    $nodeTask = if ($null -eq $service) { Get-NodeTask } else { $null }
    if ($null -eq $service -and $null -eq $nodeTask) {
        throw "找不到 Windows 服务 $ServiceName 或计划任务 $NodeTaskName。请先安装 Node"
    }
    if (!(Test-Path -LiteralPath (Join-Path $NodeHome 'node.json'))) {
        throw "找不到 Node 配置 $NodeHome\node.json"
    }
    $oldCommand = if ($service) { [string]$service.PathName } else { $nodeTask.Actions[0] }
    $newExecutable = New-NodeRelease
    $newCommand = '"{0}" serve "{1}" --web 8787' -f $newExecutable, $NodeHome
    try {
        Remove-Item -LiteralPath (Join-Path $NodeHome 'console.url') -Force -ErrorAction SilentlyContinue
        if ($service) {
            Enable-ServiceRecovery
            Set-ServiceCommand $newCommand
            Restart-Service -Name $ServiceName -Force
        } else {
            $background = Join-Path (Split-Path $newExecutable) 'pythonw.exe'
            Set-NodeTaskCommand $nodeTask $background ('-I -m link_node serve "{0}" --web 8787' -f $NodeHome)
            Stop-ScheduledTask -TaskName $nodeTask.TaskName -ErrorAction SilentlyContinue
            Start-ScheduledTask -TaskName $nodeTask.TaskName
        }
        if (Wait-NodeReady) {
            Write-Output "Link Node 已更新并恢复运行：$newExecutable"
            return
        }
        throw '新 Node 未在限定时间内就绪'
    } catch {
        Write-Warning "更新失败，正在恢复旧版本：$($_.Exception.Message)"
        try {
            if ($service) {
                Set-ServiceCommand $oldCommand
                Restart-Service -Name $ServiceName -Force
            } else {
                Set-NodeTaskCommand $nodeTask $oldCommand.Execute $oldCommand.Arguments
                Stop-ScheduledTask -TaskName $nodeTask.TaskName -ErrorAction SilentlyContinue
                Start-ScheduledTask -TaskName $nodeTask.TaskName
            }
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
$resolvedPython = (Get-Command $Python -ErrorAction Stop).Source
$argument = '-NoProfile -ExecutionPolicy Bypass -File "{0}" -Apply -PackageDir "{1}" -NodeHome "{2}" -Python "{3}" -ServiceName "{4}" -NodeTaskName "{5}" -TaskName "{6}" -ScriptCopy "{0}"' -f $copy, $PackageDir, $NodeHome, $resolvedPython, $ServiceName, $NodeTaskName, $task
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $argument
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddSeconds(15)
Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Description 'Link Node staged update with health check and rollback' -Force | Out-Null
Start-ScheduledTask -TaskName $task
Write-Output "更新已交给独立 Windows 任务 $task。Node 会先保持在线，准备完成后才重启。"
