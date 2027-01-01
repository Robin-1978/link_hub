# Link Hub 产品后续优化路线图

2027-01-01 更新。当前版本为 Node 0.32.2、MCP 0.11.1、App 0.0.88。本次变更见[原生输入状态和结果阅读](release-088.md)。

## 0.32.0 已验收范围

- 项目工作目录由接收机绑定，和手机浏览根目录分开。目录或授权改变后重建上下文。
- 复用现有工作回执，区分普通报告、执行方验证、追问和受阻。协作记录展示可见参与方的进度。
- Android 可选持续消息连接与锁屏通知，关闭进程后依靠重新同步。未增加云端推送服务或 Hub 存储。
- [安装操作单](agent-setup.md) 配合 setup 与 doctor。双节点回归覆盖真实 WSS 传输，并提供 OpenCode 真实模型自愿验收。

## 结论

Link Hub 的产品定位是连接不同机器、不同厂商 Agent 的本地优先协作与远程控制平台。

Link Hub 不与 Codex、Claude Code 或 Cursor 竞争模型能力。核心价值是让这些本机 Agent 保留自己的上下文、MCP、技能、文件和系统权限，同时通过统一的身份、网络、会话交付和移动工作台协作。

当前产品面向个人和小团队的自建使用。路线图只维护这个核心闭环，不把企业多租户、平台级调度或外部 Agent 市场纳入当前产品。

## 本轮减法结论

当前产品只保留 Node、Hub、App 和本机 Agent 适配器之间的直接闭环。

- 保留会话、消息、任务、进度、附件、可靠投递、运行状态和本机授权。
- 保留 MCP、ACP 以及 Codex、OpenCode、Claude Code、Pi 的适配器。模型、工具、MCP、技能和登录态继续由各自 Agent 管理。
- 移出产品入口的能力包括 Agent Card、能力目录与能力搜索、平台定时任务、外部 A2A HTTP、Hub 主备、多中继、企业权限矩阵和外部事件网关。
- 这些内容即使在参考文档中出现，也不代表当前版本需要配置、部署或验收。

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
| Node 与外部 Agent | 当前不接入 | 不属于当前产品边界 |
| Node 与本机编码 Agent | ACP 或厂商原生 API | 进程、会话、提示、进度、工具请求和取消 |
| Agent 与工具 | MCP | 工具、资源、提示和数据访问 |

A2A 的核心对象包括 Agent Card、Message、Task、Artifact 和任务状态更新。Link 只参考其中的 Message、Task、Artifact 和状态语义，Agent Card 不进入产品模型。参考 [A2A 核心概念](https://a2a-protocol.org/latest/topics/key-concepts/)。

这里的 A2A 对齐只是内部数据建模选择。Node 内部和节点间按这套语义保存工作，Link Device Protocol 和 Link Node Protocol 继续负责身份、加密传输、确认、补发和附件。当前产品不提供 A2A HTTP Gateway、Client 或 Agent Card，本机 App、MCP、ACP 和已有 Link Node 直接使用同一套工作模型。

MCP 继续负责工具与数据访问。参考 [MCP 架构](https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture)。ACP 继续负责客户端与编码 Agent 的会话通信。参考 [ACP 介绍](https://agentclientprotocol.com/get-started/introduction)。

## 二、统一工作模型

App 不再把聊天、任务、问题、证据和附件做成互相割裂的产品入口。Node 内部使用一个统一的 `Work` 工作对象和事件时间线。

### 工作类型

App 和 Node 只使用 `work.type` 作为工作类型。原始 `kind` 只属于事件传输层，不参与界面和收件箱判断。

- `message`
- `input_required`
- `artifact`
- `task`
- `progress`
- `result`
- `error`
- `cancelled`

### 工作状态

- `queued`
- `received`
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

App 展示一条连续时间线。协议层保留 Message、Task 和 Artifact 的语义，但界面只消费统一的 `work` 投影。原始 `task.status` 只在 Node 的任务存储和管理接口中使用。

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

- 本机 Agent 绑定与适配器状态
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

如果未来出现明确的外部互操作需求，再单独评估适配器。当前不维护外部 A2A 发现、Agent Card、HTTP Gateway 或 Client。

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

工作台按 Node 分组。用户置顶优先，其余在线节点按待确认、进行中、未读和最近真实活动排序。同步时间和 Agent 内部委托记录不参与排序。工作台保留个人会话和需要用户决策的内容。卡片显示项目名和最近会话，内部协作记录留在 Node。最近会话和其他运行中会话各有入口。离线分组使用最近的快照。

### 工作页面

一个工作页面包含：

- 当前 Agent
- 当前项目
- 当前会话
- 输出时间线
- 原生排队数量、指令预览和单独的送达待核对提示
- 原生文件变更卡片和 Diff 入口
- 确认请求
- 停止和继续
- 工作状态

会话设置支持阅读最近结果和重新同步本会话。重建手机记录前先取得原生快照，不会重发指令。当前 App 还把长命令输出折叠成单行预览，完整结果通过明确的展开操作查看。手动刷新只读取当前工作对应的会话，通知丢失时才使用 15 至 30 秒的低频恢复读取。

### 收件箱

工作台保留收件箱入口、未读数字和待处理数量。收件箱按动态、全部记录、附件筛选。标记已读保留待答问题。点开来信，在原话题回复。原生确认请求和跨项目审批在工作台直接处理。

### 附件

- Agent 发来的截图、文件和压缩包继续显示在收件箱和普通 Link 会话的原消息内
- 工作页面不复制附件列表，也不把附件拼进 Codex、OpenCode 或其他 IDE 的原生时间线
- 下载显示进度
- 下载完成后显示本地位置
- 再次点击直接打开本地文件
- 清理只删除手机副本
- Node 侧保护排队及投递结果未知的文件，无法腾出空间时拒绝新上传。工作区副本单独清理

### 通知

现有后台工作通知依赖设备连接。进程存活时，重连可补提示同步期间的状态变化。系统回收后的厂商推送仍然延后。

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

当前只采用以下路径策略。

```text
P2P 直连优先
    ↓ 失败
Hub Relay
```

当前部署使用一个可替换的 Hub。P2P 失败时回到 Hub，Hub 不可用时保留本地发件箱并在恢复后补发。暂不实现备用 Relay、Hub 主备、DHT、VPN、网络指标或自动故障编排。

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

1. Android 系统级推送，当前使用可选的 Android 前台服务、设备订阅和本地缓存
2. GitHub、Slack 和 CI 事件入口，当前产品核心不需要外部事件网关
3. Hub 主备、多中继和企业级容灾

当前不建设 Hub 运维后台。Hub 保持轻量，只负责认证、握手、发现、路径协商和加密 Relay。Token 轮换、配对数据库备份和健康检查继续使用配置文件、CLI 和现有 `/healthz`。

### P2

当前不增加新的平台级产品入口。以下能力不纳入产品基线：

- iOS 客户端
- 外部 A2A Agent 市场
- 企业组织、SSO、预算和策略
- 多租户 Hub
- 运行指标和计费

Agent 的定时或自动化需求继续使用 Agent 自己的功能或操作系统计划任务。Link 的 `ttl` 只表示工作有效期，不表示定时执行。Link 不建立平台级 Agent 能力分类、能力搜索或模型级调度器。适配器探测到的能力只用于本机运行校验，不作为 App 的配置入口。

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

第三阶段完成 App 工作状态、审计和原生 ACP 使用验收。系统级推送保持可选，不作为当前版本依赖。

第四阶段只有在出现明确用户场景时，才单独评估 Android 系统级推送、网络容灾或新的客户端。

Link Hub 的核心方向是让本机 Agent 继续使用自己的能力，同时通过 Node 接入统一的内部工作模型。Hub 负责网络和身份，Node 负责本地执行和交付，App 负责人的工作入口。

## 当前实现进度

第一阶段的 Node 核心已经落地。`link_node.a2a` 提供统一的 Message、Task、Artifact 和状态映射，SQLite 保存 Link 工作与原生 session 的独立关系。当前代码不包含 A2A HTTP Gateway、Client 或 Agent Card，Link 直接通过自身的设备和节点协议传输这些语义。

节点间的现有 TLS、P2P、Relay、确认、去重和附件分片传输继续作为 Link 传输层。App 的 NodeSession 已统一开发会话读取协调、事件失效、并发合并和旧响应重读。后续重点是实机验收，外部 A2A 互操作不属于当前路线图。

当前可交付范围包括 P0 的统一 Work 模型、Link 传输、Native session 映射、App 工作状态、事件协调器、内部 A2A 对齐测试、审计时间线、受限运行器进程配置、新 Node bootstrap 和 Windows 服务就绪回滚。系统级推送、Hub 运维后台和第三方事件入口仍需要明确的产品场景，当前不纳入版本承诺。

## 十四、当前发布结论

当前版本适合受信用户的自建预览和小团队内测。Node、Hub、App、MCP、ACP、附件、会话、审计和断线恢复形成完整闭环。P0 和 P1 的产品基线已经完成。定时工作和其他企业级能力统一留在后续评估范围，单 Hub、前台设备订阅和受信运行器是当前部署边界，公开多租户、系统级推送和操作系统级沙箱不属于这个版本的承诺。

发布前可以直接执行 `scripts/release-check.sh`，也可以逐项执行以下验收：

1. `python scripts/generate_protocol.py --check`
2. `ruff check link_node tests`
3. `python -m pip check`
4. `pytest -q`
5. `source /ssd/ssd-cache/per-mobile/env.sh && cd link_app && flutter analyze`
6. 在目标机器分别验证 Node 服务、Hub `/healthz`、App 绑定、消息、附件、会话接续和断线补发
