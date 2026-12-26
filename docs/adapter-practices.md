# 多种 Agent 接入方式的选型依据

调研日期 2026-12-23 · [开发设计](link-node.md) · [总体架构](../DESIGN.md)

**结论。** 一个节点需要同时处理三个方向的调用。IDE 里的 Agent 向本机请求协作工具，节点向本机运行器分派任务，参与节点之间相互提出委托。这三个方向分别有可复用的协议。厂商登录、原生会话和运行中的通知能力留给本机适配器处理。

本文区分协议规定、厂商实现和本机实测。下文的开发优先级是 Link Hub 的工程选择，厂商声明支持的功能仍要按部署版本验收。

当前 Node 的实现细节见[本地 Agent Adapter Registry](adapter-registry.md)。其中 `adapters.py` 是通用 ACP 通道，Codex 和 OpenCode 的原生项目列表、队列、模型和 Diff 仍由各自的项目适配器处理。

## 哪个接口解决哪个问题

| 调用方向 | 当前规范及其边界 | Link Hub 的选择 |
|---|---|---|
| IDE 或 Agent → 本机工具 | [MCP 2026-07-28 变更](https://modelcontextprotocol.io/specification/2026-07-28/changelog)引入逐请求协商和 `server/discover`。该版[传输规则](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports)允许通知，JSON-RPC 请求由客户端发起 | `link_mcp` 用 stdio 暴露工具。默认由调用方查收。能收到协议通知与能启动模型分开验证 |
| 本机客户端 → 本机 Agent | [Agent Client Protocol v1](https://agentclientprotocol.com/protocol/v1/overview) 定义会话、提示、进度和取消。[标准传输](https://agentclientprotocol.com/protocol/v1/transports)使用 stdio。[历史加载](https://agentclientprotocol.com/protocol/v1/session-setup)需要 `loadSession` 能力 | `link_node` 作为 ACP 客户端，优先支持一个接口接入多个产品。以 v1 为开发基线，暂不依赖 v2 预览功能 |
| 节点 ↔ 节点、节点 → 已有 Agent 服务 | [A2A v1.0.1 修订](https://github.com/a2aproject/A2A/releases/tag/v1.0.1)采用 1.0 协议版本。[任务生命周期](https://a2a-protocol.org/latest/topics/life-of-a-task/)允许直接返回消息或建立可跟踪的任务 | 使用 A2A 1.0，普通问答可直接返回。任务另存对端编号。反向独立委托另建请求 |
| 节点 → 无标准协议的本地程序 | [Codex 非交互模式](https://learn.chatgpt.com/docs/non-interactive-mode)与 [Claude Code CLI](https://code.claude.com/docs/en/cli-reference)都支持机器可读结果，事件格式各异 | 共用进程管理，各写解析器。按版本测试结构化输出，不解析终端画面或提示词中的自报状态 |
| 运行器 → 基础模型 | [函数调用指南](https://developers.openai.com/api/docs/guides/function-calling)展示了模型提出工具调用、应用执行并提交结果的过程 | 直接用模型 API 时由运行器负责工具循环、权限、上下文、预算和结束条件。简单的分类、提取可只执行一次 |

### 三项容易影响互操作的变化

1. **MCP 版本要按客户端处理。** [版本兼容规则](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning)允许同时服务旧式 `initialize` 和新版逐请求客户端。[官方 Go SDK 兼容表](https://github.com/modelcontextprotocol/go-sdk)列出 v1.7.0 起可覆盖这两代协议。先测常用客户端的工具发现、调用和取消，再决定是否启用 [MCP Tasks 扩展](https://tasks.extensions.modelcontextprotocol.io/specification/2026-07-28/tasks)。扩展缺失时工具直接返回本地请求编号。
2. **ACP 的权限请求是可选行为。** [工具调用规范](https://agentclientprotocol.com/protocol/v1/tool-calls)允许 Agent 自行执行工具，也允许向客户端请求许可。接上 ACP 后仍需在操作系统层限制工作区、网络和凭据。仅看到进度通知的客户端无法事前阻止工具执行。
3. **外部 A2A 服务的可靠性需要单独确认。** [A2A 规范第 3.3.1 节及任务历史规则](https://a2a-protocol.org/latest/specification/)允许发送方用 `messageId` 标识消息，服务端去重是可选能力，断线重订阅也可能遗漏中间消息。双方通过 [Agent Card 和扩展协商](https://a2a-protocol.org/latest/topics/extensions/)确认协作语义。未确认时不自动重放可能产生外部影响的委托。

## 产品接入与认证

| 产品或运行方式 | 官方能力与适用条件 | 设计取舍 |
|---|---|---|
| [OpenCode ACP](https://opencode.ai/docs/cli/acp/) | `opencode acp` 使用子进程和标准输入输出，运行独立的 ACP 服务 | 作为第一种 ACP 互操作样本。能启动进程还要检查能否获得所需模型和权限 |
| [Antigravity CLI](https://antigravity.google/docs/cli/acp/) | 支持 `agy acp` 和[非交互运行](https://antigravity.google/docs/cli/headless/) | 第二种 ACP 候选，用同一客户端验证跨产品兼容。Google 已发布 [Gemini CLI 迁移通知](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)，原 Gemini CLI 仅按存量环境验证 |
| [Codex CLI](https://learn.chatgpt.com/docs/non-interactive-mode) | `codex exec --json` 输出 JSONL，可结合 `--output-schema` 约束最终结果。默认复用本机 CLI 已保存的认证。[官方认证指引](https://learn.chatgpt.com/docs/auth?surface=cli)另有自动化凭据选项 | 作为第一种非交互 CLI 样本。个人受信环境可沿用允许的本机认证。独立服务账户按组织规定配置专用凭据 |
| [Codex SDK](https://learn.chatgpt.com/docs/codex-sdk) 与 [App Server](https://learn.chatgpt.com/docs/app-server) | SDK 支持启动、恢复线程。受管 App Server 可以接收本机工具输出，并向客户端提供运行事件 | 只在本机确实管理该线程时启用。单独启动一个服务不保证能接管 IDE 中的窗口 |
| [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview) | 支持[指定会话恢复](https://code.claude.com/docs/en/agent-sdk/sessions)和[工具许可控制](https://code.claude.com/docs/en/agent-sdk/permissions)。[第三方产品的认证要求](https://code.claude.com/docs/en/legal-and-compliance)与用户直接使用官方客户端有区别 | SDK 集成按支持的 API Key 或云端供应商认证配置。不能推定个人订阅能供平台代用户调用 |
| [Claude Code Channels](https://code.claude.com/docs/en/channels) 与 [OpenAI MCP Events](https://developers.openai.com/plugins/build/mcp-events) | 前者仍属研究预览，要求会话保持运行。后者适用于符合条件的云端会话和订阅 | 单独标记宿主事件能力。会话关闭后的执行依赖另行授权的后台入口 |
| 本地模型或普通程序 | [llama.cpp 服务器](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)可从本机 GGUF 文件提供聊天和工具调用接口 | 服务限制在本机受控范围。无需模型的程序也可返回结构化证据，适合断网和协议验收 |

**网络路径和推理路径分别验收。** 两个内网即使能互传任务，也需要单独验证运行器能否获得推理服务。若两端仅可访问中转机，云模型仍需要获准的独立出口。没有该出口时，使用本机已有模型、受信内网服务或普通程序。没有可用运行器就保留待办。中继不会代发模型请求。

## 可借鉴的工程实践

| 来源 | 观察到的实践 | 本项目采用的部分 |
|---|---|---|
| [Zed External Agents](https://zed.dev/docs/ai/external-agents) | 编辑器管理交互界面，外部 Agent 通常持有自己的运行时、模型配置和认证 | 平台保存绑定和授权结果。用户在产品本身完成登录，节点不收集各家账户密码 |
| [OpenAI Symphony 设计](https://github.com/openai/symphony/blob/main/SPEC.md) | 调度器负责并发、重试、状态核对，执行进程在独立工作区工作 | 每个 `link_node` 只调度本机任务。重启先核对进行中的执行，写入型任务隔离工作区 |
| [Google ADK 会话与状态](https://adk.dev/sessions/) | 当前会话状态和跨会话记忆分别管理，持久化方式可替换 | 显式保存任务进度和证据，不将所有私聊自动写进公共记忆 |
| [OpenHands Agent Server](https://docs.openhands.dev/sdk/guides/agent-server/overview) | 通过工作区接口接入不同执行环境 | 保持任务输入稳定，由本机选择受控执行环境。远端不能指定任意工作区 |
| [AWS 事务发件箱](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/transactional-outbox.html)、[Temporal 动作幂等](https://docs.temporal.io/activity-definition) | 将业务状态和待发事件一起提交，按外部动作设计可重试性 | 收件、调度和回执持久化。跨系统结果不明时先对账，无法确认则暂停 |
| [MCP 安全实践](https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices)、[OWASP Agent 安全指南](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html)、[Anthropic 部署隔离建议](https://code.claude.com/docs/en/agent-sdk/secure-deployment) | 分离认证受众、工具许可与系统隔离，对外来内容和模型输出做校验 | 凭据按运行器隔离。执行前由资源所在端复核。不能限制内置工具的运行器只能分到可接受其权限的隔离环境 |

## 本机核对记录

2026-12-24 在 Linux 上用本机 Codex CLI 0.180.0 和 OpenCode 2.6.6 分别执行两轮。每轮重启进程，使用隔离的工作目录、回环模型接口和合成输入。第二轮只向运行器交付新请求，两种 CLI 都从本机原生会话恢复了第一轮内容。测试没有使用个人模型凭据，也未验证 Windows 实机、真实模型费用或前台 IDE 窗口接续。另见[自动化恢复和隔离测试](../tests/test_sessions.py)。

2026-12-23 在临时目录中使用独立的用户配置路径，未注入已有模型凭据。先检查协议握手，再用三个独立节点进程和本机 `llama.cpp` 验证后台转委托。复现方式见 [README](../README.md#演示后台-agent-主动委托)。

| 程序 | 实际核对 | 本次没有证明的能力 |
|---|---|---|
| OpenCode 2.6.6 | 通过 stdio 协商 ACP v1。Beta 的 `session/new` 接收 `link`，发现 4 个 MCP 工具。OpenCode 调用本机 Qwen4，委托 Gamma 的确定性程序核对构建版本号，最终从 Beta 返回 Alpha 的 `build-6fef7fc5` 与 Gamma 记录一致 | 未验证原生会话恢复、跨网络部署或并发负载 |
| Qwen4-35B-A3B UD-IQ3_XXS | 在 `llama.cpp` 上运行两份独立模型对话。Beta 使用示例 ACP 程序和工具循环，Gamma 使用 JSON 程序与模型核验本机记录。Alpha 核对独立收件记录及版本号 | 两个节点共用一个模型服务。一次复测运行器提前退出，随后复跑通过，尚无长期成功率数据 |
| Codex CLI 0.180.0 | `codex exec --help` 列出 `--json`、`--output-schema`、`--sandbox` 和 `--ephemeral` | 未检验账户、配额、模型输出和 IDE 线程接续 |
| Claude Code 2.1.325 | `claude --help` 列出 `--print`、`--output-format`、`--json-schema` 和 `--permission-mode` | 未验证 SDK、Channels、账户或实际执行 |

以下是本次发送的初始化请求，便于在其他版本复核。一次握手只说明该版本的协议声明。适配器升级、策略或执行账户变化后重新验证。

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "initialize",
  "params": {
    "protocolVersion": 1,
    "clientCapabilities": {},
    "clientInfo": {"name": "link-hub-compat-check", "version": "0.1"}
  }
}
```

**复核标准。** 在空临时目录用标准输入输出启动受信的 `opencode acp`，将示例序列化为单行 JSON 并追加换行。检查响应编号、所选版本和能力。关闭标准输入，确认进程退出。登录提示、协议错误和超时分别记录，只有通过[开发验收](link-node.md#开发顺序与验收)的组合才启用相应能力。
