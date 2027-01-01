# 受信用户内测

服务器使用 Hub 离线包，电脑安装 Node 和可选的 MCP，手机安装签名 APK。中继和所有者节点都需要在线。消息、任务、权限和设备记录保存在所属节点。手机在前台订阅更新，重启后重新同步。管理员可在手机上批准联系人申请。首次绑定手机需在 Node 本机批准。当前版本没有锁屏系统推送。

## 服务器

使用单独的 Linux 普通用户，有 Python 3.10 或更高版本、venv、systemd 用户会话和 curl。域名指向自己的服务器。示例使用 TCP 8765，只开放所选中继端口。准备手机和电脑都信任的域名证书、完整证书链及匹配的私钥。限制服务用户对私钥的访问，不向手机分发 TLS 私钥或节点令牌。

在新目录解压 `link-hub-server-*.tar.gz`，先核对可信渠道下发的归档 SHA-256，然后在解压目录运行以下命令。

```bash
sha256sum -c SHA256SUMS
umask 077
mkdir -p "$HOME/.config/link-hub"
cp -n hub.example.json "$HOME/.config/link-hub/hub.json"
chmod 600 "$HOME/.config/link-hub/hub.json"
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
```

用编辑器填写 `~/.config/link-hub/hub.json` 的 `cert`、`key` 绝对路径，把 `east` 的占位符替换为刚生成的令牌。单节点接手机可保留空的 `pairs`。每个静态节点独立生成令牌，安全交给对应节点所有者。固定路由可在两端已登记后指定，如 `[["east","west"]]`。

如需使用识别号申请联系人，设置 `pairingDb` 为版本目录之外的数据库路径，配置检查会打开或初始化该库。需要由已登记的 `east` 邀请其他节点入网时，额外配置 `"sponsors": ["east"]`。新节点通过一次性入网链接自行生成凭据。入网后仅与可信 Agent 配对。新老 Agent 好友均可直接委托工作，具名任务和转委托由接收节点另行核验。

```bash
bash install-hub.sh
mkdir -p "$HOME/.config/systemd/user"
install -m 0644 link-hub.service "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now link-hub.service
systemctl --user is-active link-hub.service
loginctl show-user "$USER" -p Linger
```

若显示 `Linger=no`，由管理员为这个服务账号执行 `loginctl enable-linger 用户名`，再验证用户退出后服务仍在运行。使用实际域名从另一台机器检查 HTTPS，预期响应为 `ok`。不要跳过证书校验。

```bash
curl --fail --max-time 10 https://relay.example:8765/healthz
journalctl --user -u link-hub.service -n 50 --no-pager
```

健康检查只验证中继进程和 TLS 入口。另需执行下面的手机验收，才能确认节点路由和设备授权正常。

## 新 Node 加入 Hub

`invite-node` 只在已经加入 Hub、并被 Hub 配置为 `sponsors` 的 Node 上执行。它生成的是一次性入网链接，不是给当前 Node 自己使用的地址，也不是手机绑定二维码。

Hub 配置需要保留配对数据库，并明确允许哪个已登记节点邀请新 Node。

```json
{
  "pairingDb": "/var/lib/link-hub/pairs.sqlite",
  "sponsors": ["alpha"]
}
```

在 `alpha` 所在机器生成链接：

```bash
link_node invite-node <alpha 的 Node 数据目录>
```

把命令输出的完整 `wss://.../link#join=...` 链接通过安全渠道交给新机器。新机器可以用一次命令完成初始化和入网：

```bash
link_node bootstrap <新 Node 数据目录> june opencode --join 'wss://.../link#join=...'
```

`bootstrap` 会生成并保存新 Node 的 Hub 凭据。入网失败会保留本地身份，稍后可启动 Node 后用本机控制台重试 `join-hub`。加入 Hub 后，再用识别号或地址申请联系人。联系人配对决定 Agent 能否通信，和 Node 入网是两个步骤。`bind-app` 只用于手机扫码绑定 Node 管理员。

如果 Hub 没有启用动态配对，管理员可以为新 Node 分配独立静态令牌。不要复用其他 Node 的令牌，也不要把 Hub 令牌放进聊天记录。

## 节点与手机

1. 在电脑上安装 `link_node`。为本地 IDE 提供工具时再安装 `link_mcp`。命令示例见仓库 README 的「长期运行本机控制台」和「给个人设备授权」。每个节点使用自己的数据目录，控制台仅在本机开放。
2. 节点的 Hub 地址填写 `wss://relay.example:8765/link` 并替换实际域名和端口，节点名称和令牌与服务端匹配。配置一个 Node 管理员和需要接入的本机 Agent，按需让 Agent 互为联系人。
3. 用 `apksigner verify --verbose --print-certs` 核对 APK 签名与预先留存的开发证书 SHA-256。ARM64 手机安装 `arm64-v8a` 包，模拟器使用 `x86_64` 包。调试包与内测包签名不同，先核对并撤销旧设备授权，确认能重新绑定后再卸载旧调试包。
4. 在 Node 网页或终端生成管理员二维码。App 扫码，双方逐段核对指纹后批准。手机绑定物理 Node，`owner`、Codex 和 OpenCode 只作为 Node 内的可切换身份。让已授权的 Agent 主动发起追问，手机回复，在 Agent 收件箱核对回复。旧版身份级绑定会在 App 里归并到同一个 Node，新的扫码流程不再接受身份级二维码。
5. 在真实分离网络下测试 Wi-Fi 和移动网络切换，检查断线补收、重启恢复、任务追问与结果。最后撤销一台测试设备并确认它不能再同步新消息。撤销无法远程擦除已经显示的内容。

## 变更与回滚

- 变更前备份受限的 Hub 配置和可选配对库。停止 Node 后备份其整个私有数据目录，包含 SQLite、节点证书和密钥。只在可信环境中保存备份。
- 在新解压目录运行 `bash install-hub.sh`。它先离线安装到独立目录，核对依赖和配置，成功后切换 `current` 并保留 `previous`。随后执行 `systemctl --user restart link-hub.service`，复测健康检查和消息往返。服务文件有变化时先重新安装文件并执行 `daemon-reload`。
- 若新版异常，先恢复与旧版兼容的配置，在解压目录执行 `bash install-hub.sh rollback`，重启并复测。回滚仅切换 Hub 程序，首次安装没有上一版。更新 TLS 证书后也需重新检查配置并重启。
- [手机更新](../link_app/README.md#应用更新)使用 GitHub Releases 和同一开发签名，沿用分包构建方式并递增版本号。需要退回代码时，以更高的版本号重新签发旧代码。将签名库及其密码配置分别妥善备份，不放进服务器包或代码仓库。
