# Link Hub 架构

[使用指南](docs/README.md) · [通信协议](protocol/README.md) · [连接与排障](docs/connectivity.md)

Link Hub 解决两件事。不同电脑上的 Agent 可以一起完成一项工作。用户也能从手机接续电脑上的原生会话。两个场景共用 Node 的身份和连接，各自保留适合自己的历史记录。

## 组件分工

| 组件 | 负责 | 关键入口 |
|---|---|---|
| Hub | 登记节点、协助发现与建连、转发加密流量 | [中继](link_hub/__main__.py) · [节点目录](link_hub/directory.py) |
| Node | 持有本机身份、联系人、设备绑定、工作记录和附件，调用本机运行器 | [启动](link_node/__main__.py) · [存储](link_node/store.py) · [设备接口](link_node/device_api.py) |
| Link MCP | IDE 标准输入输出和脚本单次调用共用一份工具定义 | [扩展契约](docs/extension-contract.md) · [工具定义](link_mcp/__main__.py) · [简短使用约定](link_mcp/agent_contract.py) |
| 本机客户端 | 维护模型上下文、工具、登录状态和原生权限 | [客户端适配](docs/adapter-registry.md) |
| Android App | 连接已绑定的 Node，展示工作会话、收件箱和确认请求 | [设备连接](link_app/lib/channel.dart) · [会话](link_app/lib/session.dart) |

脚本用 Agent 配置调用与 IDE 相同的工具，可凭同一身份接续工作。本机用户的定时工作通过 `--owner` 单次调用，Node 用现有用户密钥验证请求，结果回到个人收件箱。两者共用 Node 任务队列。系统调度器决定触发时间。

## 信任边界

| 操作 | 生效范围 | 如何撤销或更改 |
|---|---|---|
| Node 加入 Hub | 该 Node 获得自己的中继凭据。每台电脑独立登记 | 中继管理员管理登记及路由。已有直连可能继续可用 |
| 两个 Agent 配对 | 只对双方的完整地址生效，例如 `east/codex` 和 `west/opencode` | 在接收方对应 Agent 下移除好友，拒绝新请求、取消未完成的委托并解除会话绑定 |
| 手机绑定 Node | 管理员手机可以管理本机的多个 Agent，并使用该设备可访问的工作会话 | 在电脑上撤销设备。手机已保存的内容需要另外清除 |
| 原生工具请求确认 | 由实际执行的客户端决定操作和可选答复 | 在本机或已授权的手机上处理当次请求 |

好友可以发送普通消息，也可以直接委托工作。私信自动回复开关只影响普通消息。具名任务和转委托另外检查显式授权。接收方决定运行器、目录和系统权限。移除好友无法回滚已写入的文件或外部操作。

`owner` 是本机管理员的内部收件地址。每个本机 Agent 可以向它回传消息和附件。App 和本机管理页只展示真实 Agent 及各自的好友。

## Agent 之间怎样完成工作

1. IDE 通过 MCP 的 `send` 提交请求。发送 Node 保存事件，立即返回 `eventId` 和 `threadId`。单次发送成功只表示本机已受理。
2. 两个 Node 通过[直连或中继](docs/connectivity.md#选路与断线恢复)传递事件。接收方核验身份、联系人和有效期，落盘后回执。重复投递同一事件不会创建第二项工作。
3. 带 `work={}` 的请求进入待接手状态。已配置自动运行的原生客户端可由 Node 唤醒。只有前台 MCP 接入时，需要有人或运行器接手。
4. 运行器可以返回结果、提出问题或报告受阻。答复问题时用 `replyTo` 引用问题事件。发起方持续用原请求的 `eventId` 调用 `wait_reply`。一次等待超时不会终止对端工作。
5. 结果和验证依据回到原话题。发送端可以晚些取回，IDE 无需持续开启。Node 重启时，执行结果不确定的任务进入 `blocked`，核对外部效果后再决定是否恢复。

[操作示例](docs/agent-operation.md) · [事件存储](link_node/store.py) · [任务状态](link_node/task_states.py) · [后台执行](link_node/runners.py) · [撤销逻辑](link_node/contacts.py)

## 会话边界

| 标识 | 用法 |
|---|---|
| `threadId` | 双方共享的话题。继续讨论时复用，另起话题使用 `newThread=true` |
| `eventId` | 一次发送的编号。工作请求的编号同时是接收端的任务编号 |
| `caseId` | 关联同一件事的多条工作记录。各参与者仍只能读取自己可见的内容 |
| 原生会话 ID | 每个 Node 在本机映射。对端只需知道 Link 话题编号 |
| `share` | 手机访问该绑定可用的工作会话时使用的标识 |

同一个 Link 话题可以在两端分别接续不同厂商的原生会话。接收端按本机 Agent、对端身份、话题、委托来源、执行目录和运行器策略查找绑定。目录或权限范围变化时重新隔离上下文。绑定到项目目录的工作与普通私信分开，防止普通私信获得该项目的上下文。

Node 保存协作记录和绑定关系，模型历史由原生客户端管理。手机从工作台选中的原生会话和一条 Agent 间的 Link 话题可以独立存在。通过 MCP 返回的文件在[收件箱](docs/attachments.md)里查看。

[原生会话绑定](link_node/sessions.py) · [设备会话](link_node/projects.py) · [工作页面](link_app/lib/work_controller.dart)

## 手机如何接续原生会话

手机扫描 Node 生成的二维码，在电脑确认设备指纹。重连时双方验证绑定凭据。App 订阅 `sync.changed`，根据变化范围读取快照、会话和消息增量。连接中断期间可查看已有缓存，重新认证后再恢复写操作。

Codex 和 OpenCode 由专用适配器查询原生项目、会话和活动状态。Claude Code 和 Pi 使用通用 ACP 会话。模型选项、插入指令、停止及权限确认以当前客户端实际提供的能力为准。手机无法枚举只存在于另一个终端界面里的未提交文字。

## 协议与验证

App 与 Node 使用 `link.device.v1`，Node 之间使用 `linkhub.case.v1`。内部工作记录借鉴 A2A 的 Message、Task、Artifact 和状态语义。线上格式由[协议目录](protocol/README.md)定义，当前没有对外 A2A HTTP 服务。

| 要验证的行为 | 测试 |
|---|---|
| 好友边界、删除与版本升级 | [好友协作](tests/test_collaboration.py) · [转委托](tests/test_delegation.py) |
| 双向投递、断线后恢复 | [网络](tests/test_network.py) · [设备](tests/test_devices.py) |
| 话题接续、项目隔离和真实模型 | [会话](tests/test_sessions.py) · [项目工作](tests/test_project_work.py) |
| 手机同步、原生控制与 APK 升级 | [增量同步](tests/test_device_sync.py) · [原生项目](tests/test_projects.py) · [Android 验收](tests/test_android.py) |
