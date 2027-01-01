# 自建 Link Hub

服务器运行一个 Hub，每台电脑运行自己的 Node。手机从 Node 的二维码取得 Hub 地址。只用一台电脑和一部手机也可以使用。

| 你要做什么 | 在哪里操作 |
|---|---|
| 部署中继，登记第一台电脑 | 服务器配置 `hub.json`，在第一台电脑输入独立令牌 |
| 邀请更多电脑 | 已入网且获授权的 Node 生成一次性链接，新 Node 在本机输入 |
| 让两个 Agent 工作 | 在各自 Node 上配对具体的 Agent |
| 让手机管理电脑 | 用手机扫描该 Node 的绑定码，在电脑上确认 |

## 安装中继

使用独立的 Linux 普通用户。需要 Python 3.10+、venv、systemd 用户会话和 curl。准备电脑与手机都信任的域名证书、完整证书链和匹配的私钥。示例使用 `relay.example` 和 TCP 8765，请替换成自己的地址。

在 GitHub Actions 的 Linux and macOS offline packages 工作流下载 `link-hub-server`，解开外层 ZIP 即可取得服务器压缩包。从源码制作离线包时，在仓库根目录执行 `bash scripts/package-hub.sh`。将 `dist/link-hub-server-*.tar.gz` 及通过可信渠道获得的摘要交给服务器。已有离线包时，从这里开始。

在新目录中核对归档摘要、解压并进入包含 `install-hub.sh` 的目录。

```bash
sha256sum -c SHA256SUMS
umask 077
mkdir -p "$HOME/.config/link-hub"
cp -n hub.example.json "$HOME/.config/link-hub/hub.json"
chmod 600 "$HOME/.config/link-hub/hub.json"
```

编辑 `~/.config/link-hub/hub.json`。保留已有配置，首次安装时完成以下设置。

- `cert` 和 `key` 填写服务用户可读的绝对路径。私钥留在服务器。
- 在私有终端运行 `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`，用输出替换 `tokens.east` 的占位符。每个静态节点使用独立令牌，只通过安全渠道交给对应电脑。
- 下文的入网流程需要识别号、联系人配对和一次性邀请。将 `pairingDb` 指向服务用户可写的持久路径，例如配置目录中的 `pairs.sqlite`。填写绝对路径，升级时保留数据库。
- 要让首台节点邀请其他电脑，在同一配置中加入 `"sponsors": ["east"]`。这里填 Node 名称。`pairs` 可保持为空，预设节点路由时双方都要已登记。

```bash
bash install-hub.sh
mkdir -p "$HOME/.config/systemd/user"
install -m 0644 link-hub.service "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now link-hub.service
systemctl --user is-active link-hub.service
loginctl show-user "$USER" -p Linger
```

如需无人登录时运行，且显示 `Linger=no`，可由管理员为服务账号开启 lingering。使用另一台机器核对 `curl --fail --max-time 10 https://relay.example:8765/healthz` 返回 `ok`。反向代理还需将 `/link` 的 WebSocket 升级请求转发给 Hub。

## 第一台 Node

以下命令在装好 `link_node` 的电脑上执行，假设已安装并登录 OpenCode。使用尚未创建的数据目录。命令会在本机隐藏输入 `tokens.east`，请勿把令牌放进命令行、日志或聊天。

```bash
link_node init "$HOME/.link/node" east opencode --human owner --hub wss://relay.example:8765/link
link_node serve "$HOME/.link/node" --web 8787
```

保持服务运行，另开终端执行 `link_node console "$HOME/.link/node"`。仅在本机打开打印的网址，选择 Agent 并点「接入客户端」。用 `link_node doctor "$HOME/.link/node"` 检查 `hub` 为 `online`。若只配置了静态令牌与固定路由，未启用 `pairingDb`，控制通道会显示离线。此时需分别核对实际的节点与设备连接。

已经有数据目录时，沿用现有身份。已入网的节点可跳过初始化。本地模式的节点可以使用下一节的一次性链接。

## 邀请下一台 Node

在运行中且已列入 `sponsors` 的电脑上执行下列命令。终端会显示一次性入网链接，请私下传递。

```bash
link_node invite-node "$HOME/.link/node"
```

在新电脑上选择适用的一种操作。新节点名示例为 `west`。

| 新电脑状态 | 命令 |
|---|---|
| 全新目录，已安装 OpenCode | `link_node setup "$HOME/.link/node" west --client opencode --join` |
| 已有运行中的本地 Node | `link_node join-hub "$HOME/.link/node"` |

在隐藏提示处输入完整的 `wss://…/link#join=…` 链接。节点会生成自己的凭据。没有邀请权限时，Hub 管理员可为新的节点名分配独立静态令牌，按第一台电脑的步骤接入。

## 验收和维护

- **手机**　在 Node 电脑上运行 `link_node bind-app "$HOME/.link/node"`。用 Link App 扫码，核对设备指纹后确认。切换 Wi-Fi 和移动网络，确认会话能恢复。`/healthz` 成功只说明入口可达。
- **协作**　双方在控制台选中具体 Agent，按识别号或地址配对。只添加可信好友。配对后可直接委托工作，可能执行命令和修改文件。在 IDE 中用 `list_peers` 核对地址并实际交换一次请求与结果。
- **检查**　修改配置后执行 `"$HOME/.local/share/link-hub/current/bin/link_hub" --check "$HOME/.config/link-hub/hub.json"`，通过后再重启。日志可用 `journalctl --user -u link-hub.service -n 50 --no-pager` 查看。
- **升级**　先备份受限的配置、证书和配对库。使用 SQLite 备份或停机后复制数据库。进入新包目录运行 `bash install-hub.sh`。单元文件有变化时重新安装并执行 `systemctl --user daemon-reload`。随后执行 `systemctl --user restart link-hub.service` 并复测。
- **回滚**　恢复与旧版匹配的配置后执行 `bash install-hub.sh rollback`，重启并复测。回滚只切换程序，首次安装没有上一版。
