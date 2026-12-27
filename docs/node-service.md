# Node 服务部署

Node 是本机长期运行的控制平面。它应当使用拥有 Codex 或 OpenCode 登录态的本机用户运行，不能用 Hub 账号替代原生客户端登录。

## Linux

把 Node 配置放在 `~/.link/node/node.json`，在包含 Node wheel 的发布包目录执行：

```bash
./deploy/install-node.sh
systemctl --user status link-node.service
```

安装脚本创建用户级 systemd 服务，监听 `127.0.0.1:8787`，使用 `UMask=0077`，失败自动重启。需要覆盖配置目录时设置 `LINK_NODE_HOME`。

## Windows

在 PowerShell 中以管理员身份执行：

```powershell
.\deploy\install-node-windows.ps1
```

脚本会要求输入运行服务的 Windows 用户凭据。这个用户应当就是已经登录 Codex 或 OpenCode 的用户。服务只监听本机管理页面，配置目录默认是 `$HOME\.link\node`，可用 `-NodeHome` 覆盖。

## 更新

Windows 更新不能由正在运行的 ACP/OpenCode 会话直接停止 Node。否则承载 ACP 的进程树会把更新脚本一起结束，Node 也没有机会重新启动。

发布包目录中使用下面的脚本。第一次调用只创建一个独立的 Windows 计划任务并立即返回，Node 仍保持在线。计划任务会先创建完整的新虚拟环境，再切换服务，等待 `node.lock` 和本地控制台就绪。启动失败时自动恢复旧的服务启动命令。

```powershell
$packageDir = (Resolve-Path .).Path
.\update-node-windows.ps1 -PackageDir $packageDir -NodeHome "$env:LOCALAPPDATA\Link\east" -ServiceName LinkNode -NodeTaskName link-node
```

这个脚本只更新 Node 包，不改 `node.json`、证书、数据库、原生客户端登录态或 Hub。它既能切换 `LinkNode` Windows 服务，也能切换名为 `link-node` 的已有计划任务。它用本机 `node.sock` 和锁文件确认新进程真的在线。计划任务和更新脚本必须在 Node 之外运行。不要从 ACP 中直接执行 `Stop-Service`、删除服务或用 `pip install` 后再杀掉当前 Node。首次安装仍使用 `install-node-windows.ps1`，它发现已有服务或 `link-node` 计划任务时会自动转交给安全更新脚本。

Linux 继续使用 `install-node.sh` 的独立 release 目录和 systemd 重启策略。Windows 安装脚本也会登记三次递增延迟的服务崩溃恢复。这个恢复只处理进程崩溃，人工停止服务不会被悄悄拉起。升级完成后都要检查本机控制台能打开，再检查 Hub 连接和一轮只读会话。

ACP 运行器是按回合启动的短进程，不是由 Node 常驻的第二个服务。ACP 初始化或回合中途失败时，当前回合会标记为需要核对，Node 不会偷偷重放可能已经执行过工具的请求。下一条获准工作会重新启动 ACP。Windows 上这些进程只通过重定向的标准输入输出通信，Node 使用 `CREATE_NO_WINDOW` 和隐藏启动标志，不能弹出新的黑色控制台窗口。若旧版本仍反复弹窗，应先升级 Node 包，再检查是否有旧的 Node 进程仍在运行。Windows 服务本身崩溃时由服务恢复策略拉起 Node，Node 恢复后再扫描未完成记录。
