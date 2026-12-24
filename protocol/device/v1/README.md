# 个人设备接入协议 · `link.device.v1`

[协议目录](../../README.md) · [OpenRPC](openrpc.json) · [完整报文](../../examples/device-v1.json) · [互通测试步骤](../../../docs/device-protocol.md)

设备只与所属节点通信。临时连接只处理 `device.bind`。确认后换用长期连接，设备可以查询状态和订阅变更。收发权限由节点分配。

## 谁在授权

以 `alpha/robin` 为例。Robin 在 Alpha 的本机控制台选择个人身份，给设备分配只读或收发权限。绑定只在 Alpha 生效。设备向 `beta/bot` 发起任务时，Alpha 以 `alpha/robin` 发件，Beta 按自己的联系人和能力配置检查。

| 凭据 | 由谁使用 | 用途 |
|---|---|---|
| 节点的 Hub 令牌 | Node → Hub | 登记设备路由，始终留在节点 |
| 一次性 `ticket` | 设备 → Hub | 找到本次绑定的临时连接 |
| 一次性 `code` | 设备 → Node | 在核对节点证书后提交本次绑定申请 |
| 长期 `routeToken` | 设备 → Hub | 使用这条绑定的独立路由，单独持有无法读取会话 |
| 设备证书和私钥 | 设备 → Node | 双向 TLS 认证。每条绑定单独生成，私钥留在设备 |

控制台所有者链接、联系人邀请码、MCP 令牌不能用作设备绑定码。请勿将二维码、完整绑定文本、请求头或私钥写入日志。

## 绑定与重连

```mermaid
sequenceDiagram
    participant O as 本机所有者
    participant N as Node
    participant H as Hub
    participant D as 设备
    O->>N: 选择用户和权限
    N->>H: 登记一次性 listen 路由
    N-->>O: 仅本次响应返回绑定码
    O-->>D: 在受信设备读取绑定码
    D->>H: attach 临时路由
    D->>N: 经 Hub 建立 TLS 并核对节点证书
    D->>N: device.bind
    N-->>O: 显示设备证书指纹
    O->>N: 核对并确认
    N->>H: 登记长期 listen 路由
    N-->>D: 返回授权结果并关闭临时通道
    D->>H: attach 长期路由
    D->>N: 双向 TLS，双方核对证书
    D->>N: events.subscribe
    N-->>D: 身份快照，后续发送 sync.changed
```

### 1. 取得一次性绑定码

在本机控制台生成。二维码和「复制绑定码」包含相同的 UTF-8 JSON。字段见[绑定定义](schemas/binding.json)。以下尖括号内容为占位符。

```json
{
  "protocol": "link.device.v1",
  "hub": "wss://relay.example:8765/link",
  "node": "alpha",
  "fingerprint": "<节点证书的 SHA-256 指纹>",
  "ticket": "<一次性路由令牌>",
  "code": "<一次性绑定凭据>",
  "owner": "robin",
  "writable": false,
  "expires": 1800000000
}
```

`expires` 是 Unix 秒时间戳。绑定窗口为 5 分钟，同一节点同时处理一份申请。生成后关闭弹窗无法再次读取原码，可以取消再生成。节点重启会丢弃未完成的申请。

### 2. 连接中继并验证节点

- 基础地址为绑定码中的 `hub`。生产连接使用 WSS，校验 Hub 的证书和主机名。私有 CA 需另行配置。仅本机回环测试可使用 WS。不要携带认证头跟随重定向。
- 令牌为 32 个随机字节的无填充 Base64URL 编码，共 43 个字符。首次使用 `ticket`，重连使用 `routeToken`。对令牌的 ASCII 字符串计算 SHA-256，取 64 位小写十六进制作为 `slot`。
- Node 连接 `{hub}/{node}/listen/{slot}`，使用本节点的 Hub 令牌。设备连接 `{hub}/{node}/attach/{slot}`，请求头为 `Authorization: Bearer <本次路由令牌>`。Hub 拒绝带 `Origin` 的请求。每个设备路由只接纳一对连接。
- 匹配后 Hub 向 Node 发送一个二进制帧 `connected`。设备直接发起内层 TLS 1.3 握手，协商 ALPN `link.device.v1`。通过 WebSocket 二进制帧传输 TLS 字节。设备必须先核对节点证书有效期和固定指纹，任何不符都要断开。指纹为证书 DER 的 SHA-256，以冒号分隔的小写十六进制字节。
- 内层 TLS 明文是一行一个 JSON-RPC 2.0 对象，使用 UTF-8 和换行符，单行上限 128 KiB。WebSocket 帧边界和 JSON 消息边界相互独立。请求 `id` 为 1 至 96 位字符串，首位为字母或数字，其余可额外包含 `.`、`_` 和 `-`。

### 3. 提交证书，等待本机确认

设备生成独立的自签名 X.509 证书和新的随机 `routeToken`。先在设备私有存储中保存证书、私钥、令牌和目标节点信息，再通过临时连接提交。[Android 客户端](../../../link_app/README.md)使用 P-256 与 ECDSA-SHA256。按照 [RFC 5758 §3.2](https://www.rfc-editor.org/rfc/rfc5758.html#section-3.2)，证书内外层的 ECDSA 签名算法标识都省略参数字段。

```json
{"jsonrpc":"2.0","id":"bind1","method":"device.bind","params":{"code":"<绑定凭据>","routeToken":"<新路由令牌>","certificate":"<设备证书 PEM>"}}
```

设备显示自己的完整证书指纹。本机所有者在控制台比对指纹、身份和权限，确认后节点才保存绑定。设备不能在请求里指定用户名或提升权限。

```json
{"jsonrpc":"2.0","id":"bind1","result":{"approved":true,"id":"<设备证书指纹去掉冒号>"}}
```

拒绝时 `approved` 为 `false`。绑定码错误、到期或连接中断时，临时连接可能直接关闭。若确认结果丢失，先检查本机设备列表，再用原设备凭据尝试连接。不要自动申请更高权限。

### 4. 建立业务会话

用 `routeToken` 重新计算路由，并再次按第 2 步连接。此时必须提供已绑定的设备证书并完成双向 TLS。双方分别核对固定证书。绑定记录保存在节点私有的 `node.sqlite`，包含设备证书、用户凭据摘要、路由摘要和授权范围。

节点每次启动都会核对用户身份。删除用户、将其改成 Agent 或替换其令牌后重启，旧绑定会被清理。所有者可随时在「设备授权」单独撤销一条绑定，节点会终止连接并停止重新登记该路由。如果节点证书变化，应线下重新核对并绑定。

## 接口与同步

方法、参数、返回值和错误码见 [OpenRPC](openrpc.json)。读取[快照](schemas/snapshot.json)后，按需查询[历史记录](schemas/results.json)。消息和任务共用[设备事件](schemas/event.json)，发件人字段为 `sender`。每个事件带有 `delivery`，本机受理的任务还可带有 `task` 状态和进度。

| 方法 | 参数 | 返回值或说明 |
|---|---|---|
| `sync.snapshot` | `{}` | 当前身份、联系人、路径、房间和 `writable` |
| `events.subscribe` | `{}` | 返回同样的快照，并在当前连接订阅刷新通知 |
| `message.list` | `peer`，可选 `limit`、`before` | `events` 和 `nextBefore`。从最新一页开始，页内按时间正序。用非空 `nextBefore` 取更早记录 |
| `case.get` | `caseId`，可选 `limit`、`cursor` | 从旧到新返回当前用户可见的 `events` 和 `nextCursor`。同一协作单中的其他私聊保持隔离 |
| `message.send` | `to`、`text`、`clientRequestId` | 需要收发权限。目标可为联系人或已加入的 `#房间名` |
| `task.create` | 同上，另需 `capability` | 需要收发权限。只支持一个联系人，接收方独立检查任务能力 |

查询联系人时使用完整地址，如 `west/bot`。查询房间时给快照中的房间名加上 `#`。分页默认 25 条，最多 50 条。节点可为满足字节限制缩小单页。回复追问时，在 `message.send` 中携带原 `threadId`、`caseId` 和指向问题事件的 `replyTo`。

```json
{"jsonrpc":"2.0","id":"m1","method":"message.send","params":{"to":"beta/bot","text":"请核对当前构建版本","clientRequestId":"r-001"}}
```

```json
{"jsonrpc":"2.0","id":"m1","result":{"eventId":"<事件编号>","threadId":"<会话编号>","caseId":null,"recipients":["beta/bot"]}}
```

**发送重试**　`id` 用于关联本次 RPC。`clientRequestId` 标识一次业务提交，格式与 `id` 一致。提交成功表示本节点已经记录事件。对端是否收到、任务是否完成，分别查看投递状态和任务结果。响应丢失时，同一绑定用原 `clientRequestId` 和原内容重试。新消息使用新编号。

**刷新与恢复**　先订阅，再读取会话。节点发出以下通知时，重新获取快照和当前会话。通知不包含正文，可以合并。已有事件也会更新投递状态，不能只拉取新事件。重连后重新订阅，重新读取可见会话和进行中的任务。

```json
{"jsonrpc":"2.0","method":"sync.changed","params":{}}
```

| 返回值 | 客户端应对 |
|---|---|
| WebSocket `1008` | 检查路由令牌、路径与请求头 |
| WebSocket `1013` | 路由尚未登记、正在使用或已撤销。有限退避后仍不可用时，核对节点和绑定状态 |
| TLS 验证失败 | 立即停止，不降低验证要求 |
| RPC `-32600` / `-32601` | 检查请求格式或方法。设备接口不转发节点管理命令 |
| RPC `-32602` | 检查参数、联系人权限或请求编号冲突 |
| RPC `-32003` | 设备只读，不能提交消息或任务 |
