# Node 服务部署

Node 是本机长期运行的控制平面。它应当使用拥有 Codex 或 OpenCode 登录态的本机用户运行，不能用 Hub 账号替代原生客户端登录。

## Linux

把 Node 配置放在 `~/.link/node/node.json`，在解压的 Node 离线包目录执行：

```bash
./deploy/install-node.sh
systemctl --user status link-node.service
```

安装脚本创建用户级 systemd 服务，监听 `127.0.0.1:8787`，使用 `UMask=0077`，失败自动重启。需要覆盖配置目录时设置 `LINK_NODE_HOME`。

新机器可以在安装时一起初始化。`LINK_NODE_JOIN_LINK` 只应从本机安全输入，不能写入仓库或聊天记录：

```bash
LINK_NODE_ID=june \
LINK_NODE_AGENTS=opencode \
LINK_NODE_JOIN_LINK='wss://hub.example/link#join=一次性内容' \
./deploy/install-node.sh
```

脚本会先创建 Node 身份，再兑换一次性入网链接，最后启动服务。没有 `LINK_NODE_JOIN_LINK` 时会创建本地 Node，之后可通过本机控制台执行 `join-hub`。

## Windows

在 PowerShell 中以管理员身份执行：

```powershell
.\deploy\install-node-windows.ps1
```

脚本会要求输入运行服务的 Windows 用户凭据。这个用户应当就是已经登录 Codex 或 OpenCode 的用户。服务只监听本机管理页面，配置目录默认是 `$HOME\.link\node`，可用 `-NodeHome` 覆盖。

空目录可以直接初始化。下面的命令会创建 `owner` 和 `opencode` 两个本地身份。一次性入网链接只在本机参数中使用：

```powershell
.\deploy\install-node-windows.ps1 `
  -NodeId june `
  -Agents opencode `
  -JoinLink 'wss://hub.example/link#join=一次性内容'
```

首次安装结束前，脚本会等待本地控制台实际返回 HTTP 200。仅看到 Windows 服务处于 `Running` 不代表 Node 已经就绪。

也可以先使用命令行完成初始化，再安装服务：

```powershell
python -m link_node bootstrap "$HOME\.link\node" june opencode
```

`bootstrap` 只生成本机证书、Agent 凭据和本地 owner 联系人，不会输出令牌。入网失败会保留本地 Node，方便稍后用 `join-hub` 重试。

## 让新 Agent 能工作

创建身份后，先以 Node 服务账号安装并登录所用客户端。在本机网页选择 Agent，点击「接入客户端」并确认。也可在服务运行期间执行以下命令，最后一个参数可选 `codex`、`opencode`、`claude` 或 `pi`。Claude Code 和 Pi 需要本机的 ACP 适配器。

```bash
link_node connect-client "$HOME/.link/node" codex codex
link_node status "$HOME/.link/node"
```

接入会立即启动接收端调度，沿用已有联系人的自动应答选择。每种客户端在一台电脑上只由一个 Agent 提供手机工作区。已有运行器的配置保持不变。可从管理员手机打开项目选择器验证。若选择器为空，请先在电脑创建一次原生会话，或使用 `enable-development` 指定工作区。电脑间协作需要先加入 Hub，再添加联系人。手机只需使用本机「绑定 App」的二维码。

新版离线包同时包含 Node 和 MCP。Linux 安装后可用 `~/.local/share/link-node/current/bin/link_node` 执行上述命令和全局 MCP 配置。脚本会显式重启已有服务，通过本地控制通道核对运行版本，失败时尝试恢复上一个版本。请从服务以外的终端执行。

## 更新

### 原生客户端的 Link MCP

手机创建的 Codex 或 OpenCode session 使用本机用户的全局客户端配置。Node 初始化时生成的 `mcp-<agent>.json` 是安全 profile，不会自动成为 IDE 或原生客户端的 MCP 配置。首次安装后，在同一用户下执行一次：

```bash
python -m link_node install-mcp "$HOME/.link/node" codex --client codex
python -m link_node install-mcp "$HOME/.link/node" opencode --client opencode
```

这会幂等地登记 Codex 和 OpenCode 的全局 Link MCP 配置，保留原配置并创建本地备份。已有 Codex App Server 或 OpenCode 服务需要重启一次后读取新配置。之后手机新建 session、IDE session 和不同 workspace 共用同一 Link MCP，不需要在每个项目重复配置。

旧项目若已有 `[mcp_servers.link]` 配置，可以指定该文件迁移旧的 Python 脚本入口：

```bash
python -m link_node install-mcp "$HOME/.link/node" codex --client codex --config "$PWD/.codex/config.toml"
```

安装器只改 Link MCP 的 command 和 profile，并保留其他 MCP 配置。

Windows 更新不能由正在运行的 ACP/OpenCode 会话直接停止 Node。否则承载 ACP 的进程树会把更新脚本一起结束，Node 也没有机会重新启动。

发布包目录中使用下面的脚本。第一次调用只创建一个独立的 Windows 计划任务并立即返回，Node 仍保持在线。计划任务会先创建完整的新虚拟环境，再切换服务，等待 `node.lock` 和本地控制台就绪。启动失败时自动恢复旧的服务启动命令。

```powershell
$packageDir = (Resolve-Path .).Path
.\update-node-windows.ps1 -PackageDir $packageDir -NodeHome "$env:LOCALAPPDATA\Link\east" -ServiceName LinkNode -NodeTaskName link-node
```

这个脚本只更新 Node 包，不改 `node.json`、证书、数据库、原生客户端登录态或 Hub。它既能切换 `LinkNode` Windows 服务，也能切换名为 `link-node` 的已有计划任务。它会清理旧的控制台就绪标记，等待新的本地控制台返回 HTTP 200，再认为更新成功。健康检查失败时自动恢复旧的启动命令。计划任务和更新脚本必须在 Node 之外运行。不要从 ACP 中直接执行 `Stop-Service`、删除服务或用 `pip install` 后再杀掉当前 Node。首次安装仍使用 `install-node-windows.ps1`，它发现已有服务或 `link-node` 计划任务时会自动转交给安全更新脚本。

Linux 继续使用 `install-node.sh` 的独立 release 目录和 systemd 重启策略。Windows 安装脚本也会登记三次递增延迟的服务崩溃恢复。这个恢复只处理进程崩溃，人工停止服务不会被悄悄拉起。升级完成后都要检查本机控制台能打开，再检查 Hub 连接和一轮只读会话。

ACP 运行器是按回合启动的短进程，不是由 Node 常驻的第二个服务。ACP 初始化或回合中途失败时，当前回合会标记为需要核对，Node 不会偷偷重放可能已经执行过工具的请求。下一条获准工作会重新启动 ACP。Windows 上这些进程只通过重定向的标准输入输出通信，Node 使用 `CREATE_NO_WINDOW` 和隐藏启动标志，不能弹出新的黑色控制台窗口。若旧版本仍反复弹窗，应先升级 Node 包，再检查是否有旧的 Node 进程仍在运行。Windows 服务本身崩溃时由服务恢复策略拉起 Node，Node 恢复后再扫描未完成记录。
