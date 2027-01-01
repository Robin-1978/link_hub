# 节点互联协议 · `linkhub.case.v1`

[协议目录](../../README.md) · [OpenRPC](openrpc.json) · [报文示例](../../examples/node-v1.json) · [选路与断线恢复](../../../docs/connectivity.md#选路与断线恢复)

节点间使用全双工会话。两端都能发起 `SendMessage`，每个方向同时最多一条未确认事件。等待回执时继续处理对方发来的请求。中继与直连传输相同的[业务报文](schemas/messages.json)，附件内容由 `attachment.read` 按分片读取。业务字段采用 A2A 的 Message、Task、Artifact 和状态语义。节点协议负责节点身份、P2P、Relay、幂等和附件回执。

## 建立信任

Node 入网和 Agent 配对分别处理。每台 Node 先用自己的凭据接入同一 Hub。双方也可以预先配置路由、联系人和对端证书。

### 按识别号或地址申请好友

启用 `pairingDb` 后，[Hub 目录](../../../link_hub/directory.py)向在线 Node 分配识别号。发起方可指定识别号、节点名或完整 Agent 地址。接收方核对来源和证书，未指定目标时选择本机 Agent。双方确认后才保存联系人。具体交换见[配对处理](../../../link_node/pairing.py)。

### 使用一次性联系人邀请码

下列方式使用[配对证明](schemas/frames.json)。联系人邀请码用于两个 Agent 建立联系。为新电脑登记凭据时使用[Node 入网链接](../../../docs/internal-release.md#邀请下一台-node)。

1. 邀请方生成 `lh1.<节点名>.<本机身份>.<密钥>`，5 分钟有效。密钥是 32 字节随机值的无填充 Base64URL 编码。补回末尾的 `=` 得到 Fernet 密钥字符串。对**补齐后的 ASCII 字符串**求 SHA-256，以 64 位小写十六进制表示 `slot`。完整邀请码只通过可信渠道交给对方。
2. 以 `wss://主机/link` 为基址。双方都带各自的 `Authorization: Bearer <节点令牌>`，不带 `Origin`。邀请方连接 `/{本节点}/invite/{slot}`，等待文本帧 `ready`。加入方连接 `/{本节点}/join/{slot}`。
3. 加入方生成 16 字节随机数，以 32 位小写十六进制作为 `nonce`。发送 `response=false` 的 `PairingProof`，内容为 UTF-8 JSON 经 Fernet 加密后的二进制帧。Hub 在转发的帧前加上已认证的节点名和一个 ASCII 空格。加密帧上限为 8192 字节。
4. 邀请方核验来源节点、收件地址、有效期、自签名证书、证书中的节点名和已有固定证书。本机所有者确认后，原样回送 `nonce`，交换收发地址，填写本机证书并设 `response=true`，按同样方式加密。拒绝时发送文本帧 `reject`，加入方收到 `rejected`。
5. 加入方核验对端、地址、证书和 `nonce`，发送文本帧 `accept`。双方收到 `paired` 后保存证书并建立联系人关系。Agent 好友可直接发起工作。额外的具名任务或转委托授权列表初始为空。

## 连接和直连协商

| 阶段 | 双方约定 |
|---|---|
| 中继 | 双方各用自己的节点令牌连接 `wss://主机/link/{本节点}/{对端节点}`。Hub 将两个方向的二进制通道配成一对 |
| TLS | 节点名字典序较小的一侧担任内层 TLS 服务端。TLS 1.3 双向认证，双方核对已固定的完整对端证书 |
| 握手 | 双方先发后收 [`Hello`](schemas/frames.json)，要求 `version` 为 `1.0`、`extension` 为 `linkhub.case.v1`。不匹配时断开 |
| 尝试直连 | 双方均启用时，在中继通道的 TLS 握手中协商 ALPN `link.direct.v1`。名字较小的一方发送 `offer`，另一方以相同 `id` 和 `method` 发送 `answer`。两条均使用 [`Signal`](schemas/frames.json) 结构，独立于普通 RPC 回执 |
| 切换路径 | 在有序 WebRTC DataChannel 上重新执行双向 TLS 与 `Hello`，成功后才切换。通道标签 `link`，协商模式，编号 0。ALPN `link.resume.v1` 表示支持重用最近的直连路径。恢复时仍重新认证 |

握手、信令和业务报文在内层 TLS 中逐行传输。WebSocket 帧、DataChannel 消息和 JSON 行的边界相互独立。配对证明只出现于临时配对通道。

## 投递与回执

1. 每个请求满足 `id = params.message.messageId = eventId`。唯一的 `parts[0].data` 为[节点事件](schemas/event.json)。`from` 的节点部分须与实际认证的对端一致，`to` 是一个具体地址。房间消息按成员投递，每份带相同的 `eventId` 和 `room`。
2. 接收方检查联系人、房间、任务能力、委托来源和时效。任务必须有 `caseId`、`capability`、`expiresAt`，有效期为创建后 1 秒到 7 天，只发给单个联系人。转委托的 `origin` 必须与 `replyTo` 一起提供。
3. 事务提交后才返回成功。普通事件返回 `result.message`，其编号为 `ack-` 加原编号。任务请求返回 `result.task`，任务编号为原事件编号，`contextId` 为 `threadId`。回执分别位于 `message.parts[0].data` 和 `task.metadata`，需核对 `schema`、`received` 和 `recipient`。
4. `-32602` 表示事件无效或未经授权。断线或确认超时后，发送方按原编号重投。接收方按收件人、事件编号和发件人去重，同一编号内容冲突时拒收。任务受理后，执行进度和结果通过引用原任务的 `started`、`result`、`blocked` 或 `canceled` 事件回传。

直接请求的 `replyTo` 关联原事件。发送方按收件人、话题、协作单和事件编号匹配回传。`started` 只表示接手，`question` 要求补充输入。回答时引用问题自己的 `eventId`，后续结果仍引用原请求。普通私信通过 `message` 回答，运行器失败时返回 `blocked`。仅 `responsePolicy=optional` 的私信允许通过 `skipped` 确认处理结束且没有答复。纯通知不启动运行器。MCP 的宿主会话标识及读取位置只保留在发起节点。

Node 0.33.0 根据目标 Agent 的联系人表核验发件人完整地址。好友直接发起的 `project` 请求受理后回传 `ready`，接手后回传 `started`。旧节点可能回传 `waiting_approval`。进度仅由节点在状态变化时回传，不驱动新模型回合。回答具体问题时，`replyTo` 使用该问题自己的事件编号。每项工作的结果通过原请求编号查询。
