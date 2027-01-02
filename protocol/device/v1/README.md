# 个人设备接入协议 · `link.device.v1`

[协议目录](../../README.md) · [OpenRPC](openrpc.json) · [完整报文](../../examples/device-v1.json) · [互通测试步骤](#互通验证)

设备只与所属节点通信。临时连接只处理 `device.bind`。确认后换用长期连接，设备可以查询状态、订阅变更和分片传输附件。收发权限由节点分配，附件边界见[附件设计](../../../docs/attachments.md)。

## 谁在授权

App 初装没有 Hub 地址。节点所有者从本机网页或 CLI 生成一次性管理员二维码。手机核对节点、电脑核对设备指纹，批准后节点把管理权限写入本机绑定记录。二维码中的 `admin` 仅用于提示手机，客户端不能在绑定请求中指定权限。旧的只读、收发绑定仍只代表原用户。绑定 Alpha 不会授权管理 Beta。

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
    O->>N: 为本机 Node 生成管理员绑定码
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

在本机网页或终端生成。二维码包含 UTF-8 JSON。字段见[绑定定义](schemas/binding.json)。以下尖括号内容为占位符。

```json
{
  "protocol": "link.device.v1",
  "hub": "wss://relay.example:8765/link",
  "node": "alpha",
  "fingerprint": "<节点证书的 SHA-256 指纹>",
  "ticket": "<一次性路由令牌>",
  "code": "<一次性绑定凭据>",
  "owner": "owner",
  "writable": true,
  "admin": true,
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

节点每次启动都会核对绑定对应的本机身份。删除该身份、将其改成 Agent 或替换其令牌后重启，旧绑定会被清理。所有者可随时在「绑定 App」或 CLI 单独撤销一条绑定，节点会终止连接并停止重新登记该路由。如果节点证书变化，应线下重新核对并绑定。

### 5. 自动尝试直连

长期绑定的 `events.subscribe` 返回 `p2p` 时，设备可通过当前中继会话调用 `device.offer`。未声明时继续中继。`host` 只收集本机地址，`cloudflare` 另向 `stun:stun.cloudflare.com:3478` 查询公网映射。App 不接受远端指定的任意 STUN 地址。双方只在已认证通道内交换候选地址，不记录 SDP。

使用完整 ICE 候选的 SDP，每侧最多 32768 字符。只允许一条 `m=application`，使用有序、协商模式的 `link` DataChannel，编号 0。通道打开后在其上重做双向 TLS 1.3，ALPN 为 `link.device.v1`，固定原节点与同一绑定的设备证书。再次订阅成功后切换业务。中继保留作为备用。两路共用同一套身份和权限检查，撤销绑定同时断开两路。

协商失败或直连断开时，在中继上继续收发并于 30 秒后重试。切换时重新同步快照，自动重试仅限安全读取。结果未知的写操作不可换路盲目重放。两路均失效后从第 4 步恢复。

## 接口与同步

方法、参数、返回值和错误码见 [OpenRPC](openrpc.json)。读取[快照](schemas/snapshot.json)后，按需查询[历史记录](schemas/results.json)。消息和任务共用[设备事件](schemas/event.json)，发件人字段为 `sender`。每个事件带有 `delivery`，本机受理的任务还可带有 `task` 状态和进度。

| 方法 | 参数 | 返回值或说明 |
|---|---|---|
| `device.offer` | `sdp` | 在绑定后的中继会话提交直连提议，返回应答 `sdp` |
| `sync.snapshot` | `{}` | 当前 Node 版本、身份、联系人、路径、房间和 `writable`。`threads=true` 表示支持单聊会话列表与筛选 |
| `events.subscribe` | `{}` | 返回同样的快照，并在当前连接订阅刷新通知 |
| `audit.list` | 可选 `after`、`limit` | 仅管理员可读的非内容审计记录。记录动作、身份、目标和编号，不包含消息正文、凭据或模型输出 |
| `thread.list` | `peer`，可选 `limit`、`before` | 单聊会话按本机最近活动排序。每项包含 `threadId`、首条记录前 80 字、最近事件时间和记录数。用 `nextBefore` 翻页 |
| `message.sync` | `peer`，可选 `after`、`limit` | 首次取最近一页，后续按修订游标读取新增或更新的记录 |
| `message.list` | `peer`，可选 `threadId`、`limit`、`before` | `events` 和 `nextBefore`。省略会话编号时返回该联系人或房间的全部时间线。从最新一页开始，页内按时间正序 |
| `case.get` | `caseId`，可选 `limit`、`cursor` | 从旧到新返回当前用户可见的 `events` 和 `nextCursor`。同一协作单中的其他私聊保持隔离 |
| `message.send` | `to`、`text`、`clientRequestId`，可选 `work`、`responsePolicy` | 统一发送入口。省略 `work` 是普通消息，`work={}` 创建可追踪的直接委托，可选 `ttl`。`responsePolicy=none` 只送达，不唤醒接收端 Agent |
| `task.create` | 旧版设备协议字段 | 保留用于旧设备迁移，新的 App 和 Node 管理接口不再使用 |

`work.capability` 默认是 `project`。具名任务和转委托需要额外授权。`work.ttl` 以秒计，默认 3600 秒，范围为 1 到 604800。

查询联系人时使用完整地址，如 `west/bot`。查询房间时给快照中的房间名加上 `#`。分页默认 25 条，最多 50 条。节点可为满足字节限制缩小单页。回复追问时，在 `message.send` 中携带原 `threadId`、`caseId` 和指向问题事件的 `replyTo`。

**增量同步**　Node 0.11.1 在每个可用身份的快照中提供 `sync.scope` 和 `sync.revision`。未声明时用 `message.list`。每条设备绑定按身份和联系人或房间分别保留游标。范围变化或修订回退时丢弃旧缓存。身份修订不变时跳过消息请求。

1. 不传 `after` 获取最近一页，`nextBefore` 可用于 `message.list` 查看更早的记录。传 `after=0` 表示从最早的变更开始。
2. 用返回的 `cursor` 作为下一次 `after`，`more=true` 时继续翻页。每条 `entries` 包含 `seq`、`changedAt`（Unix 秒）和 `event`。同一序号只保留最新版本。投递回执或任务状态变化会推动修订游标，原有记录的顺序不变。
3. 客户端按 `seq` 替换或插入并排序，写完这一批再保存游标。中断后重复合并不会产生重复消息。缓存不提供管理权限。审批始终使用在线快照。

**会话选择**　快照未声明 `threads` 时，客户端继续使用合并时间线。支持该能力时，单聊使用 `thread.list` 列出旧会话，发送消息和任务时携带选定的 `threadId`。新建时生成符合 [ID 格式](../../common/v1/types.json) 的随机编号，例如 UUID，首条发送前无需发起网络请求。重试沿用原请求编号和会话编号。单聊未指定会话或引用时，Node 0.10.0 默认继续最近活动的会话。两端只需交换 Link 编号。

```json
{"jsonrpc":"2.0","id":"m1","method":"message.send","params":{"to":"beta/bot","text":"请核对当前构建版本","work":{"capability":"project","ttl":3600},"clientRequestId":"r-001"}}
```

```json
{"jsonrpc":"2.0","id":"m1","result":{"eventId":"<事件编号>","threadId":"<会话编号>","caseId":null,"recipients":["beta/bot"]}}
```

### 节点管理

管理员的 `sync.snapshot` 和 `events.subscribe` 额外返回 `admin`，包括 `identities`、`membership`、`pairing` 和 `devices`。快照不包含 Hub 令牌、MCP 令牌、设备私钥、一次性邀请码或网页所有者凭据。管理员在 `thread.list`、`message.list`、`message.sync`、`message.send`、`case.get` 和 `task.create` 中可以用 `asIdentity` 指定本机身份名称。省略时使用绑定的默认收件箱。旧绑定指定其他身份会被拒绝。

身份视图的 `state` 反映本机运行器状态，具体取值见[快照定义](schemas/snapshot.json)。订阅设备只在状态改变时收到 `sync.changed`，不会依赖 Agent 之间的高频 heartbeat。

从 Node 0.12.0 起，快照中的 `peers[].autoReply` 表示当前身份是否为该联系人开启私信自动回复。仅在本机运行器支持时返回，管理员可用 `contact` 修改。仅当联系人为同节点 Agent 时会提供反向状态 `peers[].chatActive`，表示发给该联系人的新私信能否唤醒它。字段缺失表示未知。普通聊天沿用 `message.send`，回复带 `replyTo`，沿用 `threadId`。

`peers[].internal=true` 表示本机管理员 owner 路由。它只用于 Agent 回传消息、问题和附件，客户端联系人列表应隐藏该条目。这个字段只在本机 owner 联系人上返回，缺失时按普通联系人处理。

`admin.action` 接收 `operation` 和 `data`，外层参数由 [OpenRPC](openrpc.json) 定义，操作字段与 [Node 管理接口](../../../link_node/management.py) 一致。

| operation | data | 用途 |
|---|---|---|
| `identity` | `name, human` | 创建本机身份 |
| `local` | `name, other` | 两个本机身份互为联系人 |
| `request` | `name, target, note?` | 按识别号、节点名或地址申请联系 |
| `decision` | `id, action, name?` | 批准、拒绝或取消。批准未指定身份的申请时需选择本机身份 |
| `contact` | `name, address, allowed, autoReply?` | `allowed` 列出额外允许的具名任务或转委托。空数组保留好友直接协作，null 移除好友并取消未完成的相关工作。`autoReply` 单独控制私信唤醒，省略时保留原设置 |
| `task` | `name, taskId, version, action, text?` | 按版本完成或取消任务 |
| `device-revoke` | `id` | 撤销另一台设备 |
| `invite-node` | `{}` | Hub 授权的邀请方获取一次性入网链接 |

设备管理没有通用 RPC 转发入口。手机绑定、节点接入 Hub 和运行器配置只能在本机完成。旧版设备快照省略 `admin`；旧绑定升级不会产生管理权。

**发送重试**　`id` 用于关联本次 RPC。`clientRequestId` 标识一次业务提交，格式与 `id` 一致。提交成功表示本节点已经记录事件。对端是否收到、任务是否完成，分别查看投递状态和任务结果。响应丢失时，同一绑定用原 `clientRequestId` 和原内容重试。新消息使用新编号。

**刷新与恢复**　先订阅，再读取会话。节点发出以下通知时，重新获取快照和当前会话。通知不包含正文，可以合并。已有事件也会更新投递状态，不能只拉取新事件。重连后重新订阅，重新读取可见会话和进行中的任务。

```json
{"jsonrpc":"2.0","method":"sync.changed","params":{"changes":{"east/robin":{"revision":42,"peers":["west/bot"]}},"admin":false}}
```

`changes` 按完整身份地址列出受影响的消息联系人。设备只重新读取列出的联系人，身份、联系人或开发权限变化时会先读取快照。`admin=true` 表示管理员状态发生变化，设备应刷新管理快照。空参数表示无法确定范围，设备需要执行完整同步。

管理员的通知可带 `projects`，只列出该设备有权访问且内容或状态有变化的会话 `share`。空数组表示无需重读工作页。未提供范围时，前台工作页重新读取一次。项目列表、授权和审批仍以节点快照为准。

| 返回值 | 客户端应对 |
|---|---|
| WebSocket `1008` | 检查路由令牌、路径与请求头 |
| WebSocket `1013` | 路由尚未登记、正在使用或已撤销。退避重试后仍不可用时，核对节点和绑定状态 |
| TLS 验证失败 | 立即停止，不降低验证要求 |
| RPC `-32600` / `-32601` | 检查请求格式或方法。设备接口不转发节点管理命令 |
| RPC `-32602` | 检查参数、联系人权限或请求编号冲突 |
| RPC `-32003` | 绑定缺少管理员权限或写权限 |

## 开发会话和项目协作

设备在已认证的连接上访问原生会话、实时进度和授权范围内的资源。Hub 只负责转发。协议标识为 `link.device.v1`，与 Node 的软件版本分开。

| 调用 | 参数与结果 |
|---|---|
| `development.list` | 按 `source` 列出不透明的项目或指定项目下的会话，支持分页和刷新。返回标题、更新时间和数量，不返回路径或原生编号 |
| `development.folders` | 在所有者为该设备开放的工作区中列出直接下级目录。返回不透明目录编号，不能跳出工作区 |
| `development.open` | 核对 `source`、项目和会话编号后创建临时手机会话绑定 |
| `development.create` | 在已发现项目或工作区目录中创建会话并提交第一条指令。需要幂等的 `clientRequestId` |
| `development.read` | 按 `share` 读取最近的用户输入、助手回复、命令、文件变更和进度摘要。`messages` 和 `live` 各最多 24 项。`queue` 反映客户端可见的普通等待队列，每项包含安全的 `text`，以及可用时的 `clientRequestId`、`delivery: "queued"` 和 `origin: "native"`。`queued` 是普通队列总数，`queue` 返回最近最多 8 条。`steerPending` 是当前回合待插入数量，`steerPreview` 是最近一条插入原文的预览（最多 500 字符）。Codex 的插入提示仅涵盖本 Node 已确认且尚未进入历史的输入。没有等待项时省略对应字段。可能附带一条正在等待的 `prompt` |
| `development.models` | 读取原生会话当前可用的模型。返回模型标识、显示名称和可选推理强度。手机不选择时沿用会话当前模型 |
| `development.send` | 提交 `share`、`text`、`clientRequestId`，可选 `model`、`effort` 和最多 8 个已上传附件。Node 将附件复制到项目内的 `.link/attachments` 并把相对路径交给原生 Agent。模型与强度只附在空闲指令上。支持 `steer` 时可在运行中提交。通用 ACP 忙时返回 `busy`，选项已变化时返回 `rejected`，两种情况均未向模型提交指令，手机保留草稿。未确定是否提交时返回 `unknown`，不得自动重发。手动重试沿用同一编号和正文 |
| `development.interrupt` | 默认停止当前原生回合，保留已经产生的文件修改。`startQueued` 为 `true` 时，先读取普通队列首条的原生编号，再中断并按该编号启动。普通队列已空时返回 `idle` 且不中断。Link 不会从 Steer 预览重建指令。操作结果不明时返回 `unknown`，先核对进度，禁止自动重发 |
| `development.reply` | 提交 `share`、`prompt` 和 `decision`。权限请求只允许 `allowOnce` 或 `deny`。问题用 `answer`，`answers` 按从零开始的字段序号字符串索引，值为选项下标数组或允许自填时的文本 |

`admin.developmentSources` 只列出本机所有者为当前管理员手机开放的 Agent 和客户端类型。手机用 `development.list` 浏览不透明的项目、再用同一调用列出会话。Node 不返回本机目录和原生会话编号。`development.open` 只会附加已经核对过的会话，`development.folders` 和 `development.create` 只有所有者为该设备设置工作区后才可用。创建操作要求第一条指令和 `clientRequestId`，Node 在提交前记录摘要，结果不确定时返回 `unknown`，客户端不得自动重发。

手机打开会话后使用现有的 `development.read`、`development.models`、`development.send`、`development.interrupt` 和 `development.reply`。运行中能否插入取决于客户端。显式停止和发送新消息是两个独立操作。Node 只观察最近打开的会话，不为发现列表中的每个会话启动后台任务。Codex 的 App Server 增量事件会更新设备订阅，手机在会话打开时即时读取新内容。撤销开发访问会删除该设备的发现源和临时会话绑定，已在电脑上产生的修改不会回滚。

Codex 适配器在 Unix 系统上通过本机套接字连接 App Server，在 Windows 上通过标准输入输出连接。命令确认只处理带有命令、工作目录且没有额外网络或扩展权限的请求。OpenCode 适配器优先访问本机服务，可回退到 CLI 接口。选择题、布尔值、多选和简单文字问题可在手机作答。敏感、条件或不支持的表单留在电脑。电脑已处理、授权被撤销或会话发生变化时，旧回复不会自动提交到新请求。在线订阅通过 `sync.changed` 更新，Android 可通过前台服务保持订阅，连接关闭后需重新同步。

从 Node 0.33.0 起，已配对的 Agent 可直接协作，原生工具仍可提出单次操作确认。设备快照不再包含项目授权，管理操作不再接受 `collaboration`。

### 并行请求与会话控制

同一设备可按 JSON-RPC 的 `id` 并行等待不同请求。跨会话的返回顺序不固定，同一会话的发送、审批与中断保持有序。原生历史和模型列表读取不占用写锁，取得原生连接后读取预算为 30 秒，不限制模型回合时长。开发操作和附件读取合计最多 32 个在途请求，超出时返回 `-32000`。撤销设备绑定会终止相应的请求和工作区授权。设备断线不会撤销已经受理的工作。

`development.read.controls` 列出本次会话实际提供的 `model`、`effort`、`interrupt`、`steer`。模型和推理选项由 `development.models` 返回，通用 ACP 使用会话级 `efforts` 与 `currentEffort`，原生客户端可按模型提供 `efforts`。隐藏未声明的控件。工作台上的 Agent 状态 `unavailable` 表示其后台协作进程停止，独立的原生会话仍可访问。

通用 ACP 创建会话后立即返回 `share`，随后通过 `sync.changed` 通知进度。允许一次和拒绝通过 `development.reply` 提交，审批只在本机内存保存。中断只有收到确认才返回 `interrupted`。取消结果不确定时返回 `unknown`，已产生的副作用需人工核对。

### 工作通知与进度

`sync.changed.alerts` 可选，单次最多 8 条。只有新变化会生成提醒，首次订阅不重放。每条带 `kind` 和跳转所需的标识。原生会话使用 `share`，工作回复使用 `agent/peer/caseId`。个人收件箱收到 `responsePolicy=none` 且无 `replyTo`、`caseId` 或房间的单独私信时，`kind=message`，使用 `agent/peer/eventId` 定位。提醒不含正文、目录、验证依据和授权内容。客户端重新检查本机绑定后读取最新状态。提醒不能用于授权或执行。

`case.get` 首屏返回当前身份可见的 `steps` 和 `stepCount`。按工作列表的顺序展示优先级最高的 50 步，事件仍独立翻页。`result` 可带最长 1024 字符的非空 `verification`，对应的工作摘要标记 `verified=true`。完成状态只表示已交付。

### 工作与会话回执

工作请求使用事件编号作为 `taskId`，协作记录按 `caseId` 分组。管理操作必须同时提交接收节点返回的任务编号和当前版本。最近四个会话只限制每个来源的快照和活跃监听，运行中会话和待确认项继续保留。通用 ACP 的 `historyOnly=true` 表示 Link 可显示历史，但下一轮使用新的原生上下文。项目名称仅含目录名，`updatedAt` 使用 Unix 秒。

附件空间不足返回 `-32005`，附件不可用返回 `-32004`。消息送达与文件仍可下载分别判断。

可写管理员的 Agent 快照中，`workSummary.item` 指向优先协作，`total` 为仍可查看的请求数。优先级从追问或受阻的工作到运行中、排队和历史结果，同优先级按本机收到的更新排序。快照不含工作正文。管理客户端可按需调用 `work.list(agent, offset, limit)` 查看标题、方向和状态，默认每页 25 条，最多 50 条。管理客户端可用 `case.get` 的 `asIdentity` 参数读取记录，不切换发件人。Link App 的工作台不展示这些内部协作摘要，也不把请求总数当作未读或待处理数量。

`development` 的条目只在有待确认请求或已就绪的原生连接提供活动信息时返回 `state`。未提供时表示没有可靠的当前状态。该字段不触发后台启动原生客户端。

## 互通验证

在仓库根目录按[测试环境说明](../../../docs/README.md#development-and-tests)准备依赖。测试会创建临时 Hub、Node、证书和设备。

```bash
python -m pytest -q tests/test_devices.py tests/test_device_sync.py tests/test_protocol.py
```

- [设备测试](../../../tests/test_devices.py)覆盖绑定、直连回退、重启和撤销。用 `-k only_one_device_binding` 单独验证只绑定一台 Node 时如何向另一台委托具名任务。
- [增量同步测试](../../../tests/test_device_sync.py)检查权限范围、游标和变更通知。
- [Dart 互通测试](../../../tests/test_app.py)和[Android 验收](../../../link_app/README.md#开发与验证)覆盖真实客户端。单机回环示例只能在本机访问。
