# Link Hub 产品后续优化路线图

本文件根据 2026-12-28 的产品审查整理，作为后续架构、App、Node、Hub 和协议工作的共同依据。

## 结论

Link Hub 的产品定位是连接不同机器、不同厂商 Agent 的本地优先协作与远程控制平台。

Link Hub 不与 Codex、Claude Code 或 Cursor 竞争模型能力。核心价值是让这些本机 Agent 保留自己的上下文、MCP、技能、文件和系统权限，同时通过统一的身份、网络、会话交付和移动工作台协作。

当前产品适合个人和技术团队的自建预览。面向公开多租户服务或企业生产环境，还需要完成可靠交付、Hub 容灾、执行隔离、推送通知和审计能力。

## 一、最终协议分层

采用 A2A-aligned 的内部业务模型，保留 Link 的网络和设备协议。

```text
App
 │ Link Device Protocol
 ▼
Node
 ├── MCP      Agent → 工具和数据
 ├── ACP      Node → 本机编码 Agent
 ├── Native   Codex App Server / OpenCode Service
 ├── Work     A2A-aligned Message / Task / Artifact
 └── Link     Node ↔ Node、Hub、设备和中继
```

| 场景 | 协议 | 责任 |
| --- | --- | --- |
| App 与 Node | Link Device Protocol | 绑定、认证、同步、附件和 Node 管理 |
| Node 与 Node | Link Protocol 承载 A2A 业务数据 | 节点身份、P2P、Relay、可靠交付 |
| Node 与外部 Agent | 当前不接入 | 未来有真实 IDE 互操作需求时再增加独立适配器 |
| Node 与本机编码 Agent | ACP 或厂商原生 API | 进程、会话、提示、进度、工具请求和取消 |
| Agent 与工具 | MCP | 工具、资源、提示和数据访问 |

A2A 的核心对象包括 Agent Card、Message、Task、Artifact 和任务状态更新。Link 当前采用其中适合内部协作的 Message、Task、Artifact 和状态语义。参考 [A2A 核心概念](https://a2a-protocol.org/latest/topics/key-concepts/)。

这里的 A2A-first 是内部业务模型的选择。Node 内部和节点间始终按这套语义保存工作，Link Device Protocol 和 Link Node Protocol 继续负责身份、加密传输、确认、补发和附件。当前产品不提供 A2A HTTP Gateway 或 Client，本机 App、MCP、ACP 和已有 Link Node 直接使用同一套工作模型。

MCP 继续负责工具与数据访问。参考 [MCP 架构](https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture)。ACP 继续负责客户端与编码 Agent 的会话通信。参考 [ACP 介绍](https://agentclientprotocol.com/get-started/introduction)。

## 二、统一工作模型

App 不再把聊天、任务、问题、证据和附件做成互相割裂的产品入口。Node 内部使用一个统一的 `Work` 工作对象和事件时间线。

### 工作事件

- `message`
- `question`
- `progress`
- `evidence`
- `artifact`
- `approval_required`
- `input_required`
- `result`
- `error`
- `cancelled`

### 工作状态

- `draft`
- `queued`
- `sent`
- `received`
- `accepted`
- `running`
- `waiting_input`
- `waiting_approval`
- `completed`
- `failed`
- `cancelled`
- `unknown`

### A2A 映射

| Link 工作事件 | A2A 对象 |
| --- | --- |
| 普通即时对话 | Message |
| 需要执行的工作 | Task |
| 运行进度 | Task Status Update |
| 文件、截图、日志 | Artifact / Part |
| 追问 | Message |
| 取消操作 | Cancel Task |

App 展示一条连续时间线。协议层仍区分 Message 和 Task，因为它们的生命周期不同。

## 三、会话和上下文

每个工作保持以下编号映射。

```text
Link threadId
    ├── A2A contextId
    ├── A2A taskId
    └── Native sessionId
```

- `threadId` 是 Link 的用户会话编号
- `contextId` 是 A2A 对话上下文
- `taskId` 是一次 A2A 工作
- `native sessionId` 是 Codex 或 OpenCode 的原生会话

这些编号由 Node 本地映射，不假设各协议必须使用相同编号。用户只看到 Link 会话，原生 session 由 Node 自动管理。

## 四、Node 和 Hub 的边界

### Node 负责

- 本机 Agent 发现和能力描述
- Link 内部 A2A 对齐模型
- ACP 进程管理
- Codex、OpenCode 和其他原生适配器
- 会话映射
- 消息、任务和附件持久化
- 本机权限检查
- 幂等、去重和断线补发
- 人工确认和操作审计
- Agent 运行状态

### Hub 负责

- 节点登记
- 身份认证
- 节点发现
- 路径协商
- P2P 建连辅助
- 加密中继
- 在线状态

Hub 不负责模型推理，不保存完整会话上下文，也不决定本机是否执行。

## 五、内部模型边界

当前产品只采用 A2A 的内部 Work、Message、Task、Artifact 和状态模型，不提供 A2A HTTP Gateway 或 Client。Link Device Protocol 与 Link Node Protocol 负责身份、可靠交付、附件和设备权限。这样 App、MCP、ACP、原生服务和 Link Node 可以直接协作，不需要再经过额外 HTTP 层。

未来 IDE 或独立 Agent 原生支持 A2A 时，再增加独立适配器读取它的能力描述，映射 `contextId`、`taskId` 和 Artifact，并接回 Link 时间线。当前不为此维护 HTTP Gateway 或 Client。

### 内部模型范围

- Message
- Task
- Artifact
- 状态更新
- contextId、taskId、messageId 映射

### Link 扩展字段

A2A 需要少量 Link 扩展来表达本地身份和执行边界。

- `link.nodeId`
- `link.agentId`
- `link.threadId`
- `link.clientRequestId`
- `link.approvalId`
- `link.attachmentId`
- `link.executionMode`
- `link.sourceDevice`
- `link.deliveryReceipt`

这些扩展只表达身份、权限、幂等、附件和交付状态，不再重新定义一套任务业务协议。

## 六、Adapter Registry

适配器统一提供以下能力。

- `probe`
- `start`
- `emit`
- `inspect`
- `stream`
- `resume`
- `cancel`

| Agent | 首选接入 |
| --- | --- |
| Codex | App Server，ACP 作为兼容路径 |
| OpenCode | 原生本地服务，ACP 作为兼容路径 |
| Claude Code | ACP 或结构化 CLI |
| Pi | ACP |
| 外部 A2A Agent | 未来按需增加独立适配器 |
| 普通程序 | 结构化 CLI |

本机 Agent 继续使用自己的模型、登录态、MCP、技能和系统权限。Node 只负责把获准的工作转换为对应适配器的输入。

## 七、可靠交付

### 必须实现

- 发件 Node 先落盘
- 每条事件有全局事件编号
- 接收端返回确认
- 相同请求编号不得重复执行
- 断线后按序号补发
- 超时不直接判定为失败
- 结果未知时先查询
- 取消请求区分“已请求”和“已生效”
- 结果和附件分别确认
- 中途重启后恢复未完成记录

### 运行状态

Node 发送低频状态更新：

- `queued`
- `running`
- `waiting_input`
- `waiting_approval`
- `completed`
- `failed`
- `unknown`

不让两个 Agent 互相高频发送 heartbeat。Node 作为运行状态来源，减少模型调用和通信开销。

## 八、App 优化

### 工作台

只展示 Node、Agent、在线状态、当前工作、未读数量和待确认事项。隐藏 owner、内部身份、ACP、MCP、contextId、taskId 和 Relay 细节。

工作台按 Node 分组，每组按最近有活动的 Agent 排序。待确认事项和异常置顶，普通历史工作不在首页平铺。

### 工作页面

一个工作页面包含：

- 当前 Agent
- 当前项目
- 当前会话
- 输出时间线
- 排队内容
- 附件
- 确认请求
- 停止和继续
- 工作状态

### 收件箱

工作台只显示入口和未读数字。Agent 主动消息、附件和确认请求进入收件箱，点击后回到固定 `threadId` 的 Link 会话。

### 附件

- 附件显示在原消息内
- 下载显示进度
- 下载完成后显示本地位置
- 再次点击直接打开本地文件
- 清理只删除手机副本
- Node 侧按配额和期限清理

### 通知

后续加入系统推送，覆盖 Agent 完成工作、需要回答、需要批准、附件准备完成、Node 离线和工作失败。

## 九、安全设计

### 受信本机模式

- 继承 Codex、OpenCode 或 Claude Code 的本机权限
- 适合个人开发机和受信内网
- 产品明确提示本机账号权限边界

### 受限执行模式

- 限定工作区
- 限定网络
- 限定凭据
- 限定工具
- 高风险操作需要人工批准
- 保存完整审计记录

Link Hub 默认可以继续提供受信本机模式，但不能把它描述为操作系统级沙箱。

## 十、Hub 和网络

继续采用以下路径策略。

```text
P2P 直连优先
    ↓ 失败
Hub Relay
    ↓ 不可用
备用 Relay
```

后续增加：

- Hub 主备
- 多中继
- 中继健康检查
- 节点自动切换
- 延迟和带宽监控
- Hub 断线告警

不在当前阶段自己实现完整 VPN，也不引入 DHT。直连和中继的网络能力应保持独立，必要时可以复用 Tailscale 或 NetBird 的网络层。

## 十一、开发优先级

### P0

1. 建立统一 Work 数据模型
2. 固化 Node 内部 A2A 对齐的 Work 模型
3. 将 Node 间协作映射为 A2A Message、Task 和 Artifact
4. 完成事件序号、确认、补发和幂等
5. 固定 Link thread 与原生 session 的映射
6. 统一 App 工作台、收件箱和工作页面状态
7. 增加内部 Work、ACP、附件和断线测试

### P1

已完成：

1. 工作审计时间线，包含 Node 审计读取和非内容事件记录
2. 受限执行模式，使用进程环境配置，操作系统沙箱仍由部署环境提供
3. Agent 运行状态和低频订阅通知
4. 本机 Web 管理控制台和设备管理入口

明确延后：

1. Hub 主备和多中继，当前自建预览使用单 Hub
2. Android 系统级推送，当前使用 App 前台设备订阅和本地缓存
3. GitHub、Slack 和 CI 事件入口，当前产品核心不需要外部事件网关
4. Agent Card 管理，当前不接入外部 A2A HTTP

### P2

当前只保留两项小范围产品增强：

1. Agent 能力搜索
2. 定时工作

以下能力属于大规模部署阶段，当前不纳入产品基线：

- iOS 客户端
- 外部 A2A Agent 市场
- 企业组织、SSO、预算和策略
- 多租户 Hub
- 运行指标和计费

### 两项可选增强的具体逻辑

#### Agent 能力搜索

当前 Node 已经保存能力基础信息：联系人允许的 `Skill`、运行器的 `auto` 列表、Adapter Registry 的技术能力，以及 `list_peers` 返回的 `allowedIncomingTasks`。缺少的是面向用户的目录和筛选入口。

最小版本只搜索已配对且当前身份有权看到的 Agent，不建立全局市场。Node 汇总以下字段：

- Agent 地址和所属 Node
- 能力名称与简短说明
- 当前在线状态和运行状态
- 支持的运行器与 Adapter
- 当前项目范围
- 最近更新时间

用户选择结果后仍要经过现有联系人和能力授权。搜索只帮助找到目标，不自动扩大权限，也不让 Hub 获得能力目录的业务内容。

#### 定时工作

当前任务的 `ttl` 只表示有效期，不代表定时执行。定时工作应由 Node 持有计划，Agent 只在到期后被唤醒。

最小版本支持一次性执行和固定间隔执行。每个计划保存目标 Agent、工作内容、附件引用、时区、下一次执行时间、最近一次结果、暂停状态和幂等编号。到期时 Node 先落盘工作事件，再进入现有队列。Node 离线时保留计划，恢复后按补发策略执行，不由 App 计时，也不依赖 Agent heartbeat。

计划必须支持暂停、恢复、取消、错过执行策略和并发限制。首版不引入复杂 Cron 表达式、跨租户日历和模型级调度器。

## 十二、发布验收标准

### Agent 协作

- Codex 与 OpenCode 可以跨 Node 对话
- Claude Code 或 Pi 可以通过 ACP 接入
- 内部 Work 模型可以在 Link Node 之间传输 Message、Task、Artifact 和状态
- 普通消息和长期任务都能完成
- 工作可以追问、暂停、取消和继续

### 网络

- P2P 成功时自动直连
- P2P 失败时自动中继
- 断线后不重复执行
- Hub 重启后任务状态不丢失
- Node 重启后未完成工作可恢复

### App

- 多 Node 分组正确
- Agent 和项目不会混淆
- 工作台只显示需要关注的内容
- 消息、附件和审批都能回到原工作
- 下载失败可重试
- 离线缓存不会覆盖新内容

### 安全

- Hub 看不到业务明文
- 设备证书可以单独撤销
- 附件有权限和有效期
- 远端 Agent 不能决定本机执行权限
- 凭据不进入 Hub、日志或 Git
- 高影响动作有审计记录

## 十三、明确不做的事情

- 不替换 Codex、OpenCode 或 ACP 的原生上下文管理
- 不在 Link Node 内重复实现模型调用循环
- 不把 Hub 变成模型服务
- 不把所有 Agent 上下文复制到 Hub
- 不把 App 设计成通用聊天软件
- 不在早期构建复杂企业权限矩阵
- 不在早期实现公共多租户 SaaS
- 不让 ACP 适配器承担 A2A 业务语义

## 实施顺序

第一阶段实现统一 Work 模型和 Link 内部的 A2A 对齐语义。外部 A2A HTTP 互操作不属于当前阶段。

第二阶段实现 Node 间内部 Work 传输和可靠交付。

第三阶段完成 App 工作状态、推送和审计。

第四阶段按实际需求扩展 Hub 容灾、外部平台和更多客户端。

Link Hub 的核心方向是让本机 Agent 继续使用自己的能力，同时通过 Node 接入标准 A2A 协作网络。Hub 负责网络和身份，Node 负责本地执行和交付，App 负责人的工作入口。

## 当前实现进度

第一阶段的 Node 核心已经落地。`link_node.a2a` 提供统一的 Message、Task、Artifact 和状态映射，SQLite 保存 Link 工作与原生 session 的独立关系。当前代码不包含 A2A HTTP Gateway 或 Client，Link 直接通过自身的设备和节点协议传输这些语义。未来出现真实的 IDE A2A 接入需求时再增加独立适配器。

节点间的现有 TLS、P2P、Relay、确认、去重和附件分片传输继续作为 Link 传输层。后续重点是可靠交付、Hub 主备、设备推送和管理体验。外部 A2A 互操作只有在目标 IDE 提供稳定支持后再单独评估。

当前可交付范围包括 P0 的统一 Work 模型、Link 传输、Native session 映射、App 工作状态、内部 A2A 对齐测试、审计时间线和受限运行器进程配置。Hub 主备、系统级推送、统一管理视图和第三方事件入口仍需要额外的部署资源或明确的产品场景，暂不伪装成已完成能力。

## 十四、当前发布结论

当前版本适合受信用户的自建预览和小团队内测。Node、Hub、App、MCP、ACP、附件、会话、审计和断线恢复形成完整闭环。P0 和 P1 的产品基线已经完成。Agent 能力搜索和定时工作是后续可选增强，单 Hub、前台设备订阅和受信运行器是当前部署边界，公开多租户、系统级推送和操作系统级沙箱不属于这个版本的承诺。

发布前可以直接执行 `scripts/release-check.sh`，也可以逐项执行以下验收：

1. `python scripts/generate_protocol.py --check`
2. `ruff check link_node tests`
3. `python -m pip check`
4. `pytest -q`
5. `source /ssd/ssd-cache/per-mobile/env.sh && cd link_app && flutter analyze`
6. 在目标机器分别验证 Node 服务、Hub `/healthz`、App 绑定、消息、附件、会话接续和断线补发
