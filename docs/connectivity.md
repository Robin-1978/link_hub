# 连接和排障

[Hub 部署](internal-release.md) · [Node 服务](node-service.md) · [节点协议](../protocol/node/v1/README.md) · [设备协议](../protocol/device/v1/README.md)

两台电脑可以分处不同内网，各自主动连接同一台 Hub。手机也可以单独连接其中一台 Node。无需把 Node 管理页或本机 MCP 暴露到公网。

## 看到的状态代表什么

| 检查项 | 能确认的事 |
|---|---|
| Hub `/healthz` 返回 `ok` | 该 HTTPS 入口可达 |
| `link_node doctor` 中 `hub=online` | 该 Node 的 Hub 控制连接在线 |
| MCP `list_peers` | 当前 Agent 能联系哪些地址，节点间使用本机、直连还是中继路径 |
| `link_node apps` | 这台电脑上的设备绑定及各条绑定当前的在线状态 |
| 手机节点卡片 | 这部手机到该 Node 的设备连接 |

这些连接独立建立。即使电脑之间是 `direct`，手机仍可能显示离线。`boundPhones` 是绑定数量，在线情况请用 `apps` 查看。

## 选路与断线恢复

- **同一 Node** 直接在本机交付。跨机前，先确认两个 Agent 已配对。
- **Node 到 Node** 优先复用可用的已认证路径。重连时可以用最近 24 小时内记录的直连端点重新握手。旧路径不可用时回到 Hub，在中继上继续交付并尝试 WebRTC。网络允许并且证书核验通过后切换到直连。
- **手机到 Node** 先通过 Hub 找到绑定对应的设备通道，验证证书后再协商直连。直连失败时保留可用的中继路径。两条路径都断开后需要重新经 Hub 建连。
- **Hub 暂时不可用** 已建立的直连可能仍可用。新入网、配对、手机首次连接和依赖中继的交付会受影响。

断线时 Node 保留未确认的发件记录。读取可以重试。若一次写入的结果未知，先凭原请求编号或会话历史核对，避免同一条操作执行两次。

## 直连和隐私

公网 Hub 默认使用 `stun:stun.cloudflare.com:3478` 发现公网映射。STUN 服务能看到请求来源，已授权的对端能看到协商交换的网络候选地址。局部网络策略、NAT 和 UDP 限制都可能导致协商失败。中继仍可正常完成工作。

若只允许中继，在本机备份私有 `node.json` 后将以下 `direct` 字段合并到顶层。保留其他配置，等工作结束后从独立终端重启本机 Node。

```json
{
  "direct": {
    "peers": [],
    "devices": false
  }
}
```

`peers` 填远端节点名，空数组表示不与其他 Node 直连。`devices` 控制已绑定的手机。移除最后一个指向远端节点的联系人会撤销该节点的可用路径。若要撤销手机，请在设备管理中单独处理。

## 手机只连不上某台 Node

在出问题的电脑上执行，替换实际数据目录。下列命令只读取状态。

```bash
link_node doctor "$HOME/.link/node"
link_node apps "$HOME/.link/node"
```

1. **服务不可用**　先核对数据目录和启动用户。Linux 离线安装可用 `systemctl --user status link-node.service`。Windows 登录任务可用 `Get-ScheduledTask -TaskName link-node`。
2. **Hub 显示 local 或 offline**　检查该机是否已入网、域名证书是否有效、代理是否转发 `/link` 的 WebSocket。保留现有数据目录和身份。
3. **手机提示节点离线、通道占用或授权已撤销**　Hub 的 `1013` 表示当前找不到可用的设备监听，或它已被占用。检查 `apps` 是否列出预期绑定、是否另有连接正在使用它。退出重复会话后在手机上重连。单凭错误码无法判断是哪种原因。
4. **绑定缺失或已经撤销**　核对电脑和手机对应的节点，确认后重新扫码。证书不匹配时先核验指纹及数据目录，不要绕过证书检查。
5. **节点在线但没有模型输出**　检查 `doctor` 中客户端路径、工作区和运行器状态。用同一用户在独立测试会话中做一次实际请求。仅通过启动检查不能证明模型已登录或有可用额度。

[传输实现](../link_node/transport.py) · [直连恢复](../link_node/resume.py) · [设备路由](../link_node/device_routes.py) · [网络回归](../tests/test_network.py)
