# 在电脑上安装 Link Node

先在运行 Node 的用户账号下登录原生客户端。使用 Python 3.10 或更新版本。每台机器使用独立的节点名、目录和证书。手机只安装 APK，电脑按下面两种方式任选一种。

## 让本机 Agent 协助安装

已取得源码时可请本机 Agent 按仓库中的 `docs/agent-setup.md` 操作。在已安装的环境中，用 `link_node setup HOME NODE --client opencode --workspace PATH` 接入客户端。将 HOME 换成 Node 数据目录，NODE 换成节点名，PATH 换成已有的工作区绝对路径。已有 Node 会复用，没有运行服务时在前台启动。可用 `--join` 在本地隐藏输入一次性入网链接，`--bind-app` 在私人终端扫码确认，`--install-mcp` 显式配置 Codex 或 OpenCode。用 `link_node doctor HOME` 核对运行版本、Hub、设备、客户端与工作区，无需展示口令。

手机工作区用于浏览。接收其他 Agent 的项目委托时，只有本机明确设置的 `--project PATH` 或 `bind-project HOME AGENT --directory PATH` 才会改变执行目录。目录由该机所有者决定。更换前请完成或取消未结束的协作，变更后会使用新的原生会话。

## 从源码试用

在仓库根目录运行。示例节点名是 `studio`，首个 Agent 是 `codex`。已有节点跳过 `bootstrap`，沿用原来的目录。若这是首台用静态令牌接入 Hub 的电脑，使用 Hub 部署指南中的 `init --hub` 代替 `bootstrap`。服务启动后保持终端打开。

Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install ./link_node ./link_mcp
.venv/bin/link_node bootstrap "$HOME/.link/node" studio codex
.venv/bin/link_node serve "$HOME/.link/node" --web 8787
```

Windows PowerShell

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .\link_node .\link_mcp
.\.venv\Scripts\link_node.exe bootstrap "$HOME\.link\node" studio codex
.\.venv\Scripts\link_node.exe serve "$HOME\.link\node" --web 8787
```

另开一个终端。Linux 运行 `.venv/bin/link_node console "$HOME/.link/node"`，Windows 运行 `.\.venv\Scripts\link_node.exe console "$HOME\.link\node"`。只在本机打开打印的私有网址。继续到“第一次连接”。

## 用离线包长期运行

已拿到离线包时，直接解压并进入解压后的根目录，确认其中同时有安装脚本、README 和 wheel 文件。发布页的 APK 用于 Android。需要自行制作电脑离线包时，在有网络的同平台电脑上进入源码根目录，用目标机器相同的 Python 小版本和 CPU 架构构建。Windows 的依赖与 Linux 不通用。

| 构建平台 | 在源码根目录执行 | 产物 |
|---|---|---|
| Linux | `python3 scripts/package-node.py` | `dist/link-node-<版本>-linux-<架构>.tar.gz` |
| Windows | `py -3.13 scripts\package-node.py` | `dist\link-node-<版本>-win-amd64.zip`（x64） |

### Linux 用户服务

进入**解压包根目录**。需要 Python 的 venv 模块和可用的 systemd 用户会话。

```bash
sha256sum -c SHA256SUMS
LINK_NODE_ID=studio LINK_NODE_AGENTS=codex ./install-node.sh
systemctl --user status link-node.service
"$HOME/.local/share/link-node/current/bin/link_node" console "$HOME/.link/node"
```

默认数据目录为 `~/.link/node`，可用 `LINK_NODE_HOME` 指定已有目录。服务登录时启动。需要注销后仍运行或无人登录时启动，可由本机管理员按需开启用户 lingering。

### Windows 登录任务

在已经登录原生客户端的用户下打开 PowerShell，确认 `python --version` 与离线包 README 中的版本一致。从**解压包根目录**运行。

```powershell
.\install-node-windows.ps1 -NodeId studio -Agents codex
Get-ScheduledTask -TaskName link-node
```

首次安装创建当前用户的登录任务，通过 pythonw 在后台运行，默认配置目录为 `$HOME\.link\node`。使用脚本打印的命令在本机查看控制台链接。用户退出登录后，任务无法继续依赖该桌面会话。已有服务或任务由独立的更新脚本接管。脚本交接成功只表示升级已安排，需再核对实际版本。安装包和目录在核对前都要保留。

## 第一次连接

1. 在电脑打开 Node 本机控制台。单机试用可以不加入 Hub。要连接手机或其他机器，点击「加入 Hub」，使用管理员提供的一次性入网链接。也可在运行中的 Node 上使用 `link_node join-hub <数据目录>` 隐藏输入。不要把链接、令牌或控制台网址贴到聊天中。
2. 选中 Agent，点击「接入客户端」，选择已安装并登录的客户端。可指定本机已有目录的绝对路径，授权管理员手机通过该 Agent 打开或新建项目。每种客户端由一个 Agent 提供工作区。Claude Code 和 Pi 需安装对应的 ACP 桥接程序。首次使用通用 ACP 建议直接指定工作区。
3. 点「绑定 App」，用手机扫码并在电脑核对授权。先绑定手机也可以。已有手机可在「绑定 App」找到对应设备，选择「设置工作区」或「更改工作区」，该操作应用于这台手机的所有本机 Agent。目录外的通用 ACP 历史暂时隐藏，重新授权原目录可找回。Codex 与 OpenCode 保留原生项目发现。
4. 从手机工作台点 Agent，选择项目或「打开其他目录」，发送一条只读指令，确认能看到原始输入和最终结果。
5. 如需 Agent 主动联系其他机器，在对应的 IDE 配置 Link MCP。给双方的 Agent 添加联系人。用 `list_peers` 核对当前身份，发送一条消息并用返回的 `eventId` 等待答复。执行类请求使用 `work={}`，接收端 Node 0.33.0 对新老 Agent 好友直接受理。运行器可能运行命令、修改文件并使用模型额度。只添加可信好友。

## 本机命令和验证

下文的 `link_node` 指对应安装目录的程序。Linux 离线安装使用 `~/.local/share/link-node/current/bin/link_node`，Windows 使用安装目录中的 `Scripts\link_node.exe`。示例只对实际已创建的 Agent 执行。

```bash
link_node doctor "$HOME/.link/node"
link_node connect-client "$HOME/.link/node" codex codex --workspace "$HOME/ws"
link_node install-mcp "$HOME/.link/node" codex --client codex
```

已有运行器时跳过 `connect-client`，只在需要 IDE 主动协作时执行 `install-mcp`。`connect-client` 只用于未配置运行器的身份。`install-mcp` 配置当前操作系统用户的全局客户端，保留其他 MCP 并备份原文件。重启对应客户端后用 `list_peers` 核对 `self`。若客户端使用了独立配置，可通过 `--config` 指定目标文件。

要单独为手机调整工作区，可先运行 `link_node apps <数据目录>`，再运行 `link_node enable-development <数据目录> --device <设备编号> --workspace <目录>`。移除设备或关闭授权会清理相关记录，操作前备份数据目录。

## 升级和回滚

**升级到 0.33.0 前先检查好友。** 所有已配对的 Agent 都可直接发起工作，包括以前只能发消息的好友。移除不信任的联系人。旧版仍在等待项目批准的委托会被取消，如有需要请重新发起。

1. 在电脑的独立终端执行 `link_node status "$HOME/.link/node"`，按需替换实际数据目录，确认没有运行中的工作。避免让这台 Node 内执行的 Agent 重启自己的宿主。
2. 保留旧包和服务配置。停止对应 Node 后备份整个私有数据目录，包含 SQLite 数据、设备绑定、证书、密钥和附件。保持备份访问权限受限。
3. Linux 离线包在新解压目录运行 `LINK_NODE_HOME="$HOME/.link/node" ./install-node.sh`。脚本会核对服务版本，启动失败时尝试恢复上一个安装目录。Windows 离线包运行 `.\install-node-windows.ps1 -NodeHome "$HOME\.link\node"`，等待独立更新任务完成。使用自定义路径时替换上述目录。
4. 源码安装在已有虚拟环境执行 `python -m pip install ./link_node ./link_mcp`，再用原来的服务或启动命令启动。更换 MCP 后重新启动对应的 IDE 客户端。
5. 使用运行服务对应的程序检查版本，例如 `link_node status "$HOME/.link/node" --expect-version 0.33.0`。再运行 `link_node doctor "$HOME/.link/node"`，检查 Hub、客户端、工作区和手机绑定。若升级失败，停服后恢复配套的旧程序、配置和数据备份，再检查服务与连接。恢复备份会丢失备份后写入的数据。
