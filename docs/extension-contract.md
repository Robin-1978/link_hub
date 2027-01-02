# Link 扩展契约

适用于 Link Node 0.35.0 和 Link MCP 0.12.0。IDE 和脚本调用同一个 `link_mcp`，使用同一组[工具定义](../link_mcp/__main__.py)、JSON 参数和返回值。Node 根据凭据确定发起身份，负责授权、排队、执行和交付。

## 一套工具，两种调用方式

| 场景 | 命令 | 身份与结果去向 |
|---|---|---|
| IDE 接入 | `link_mcp PROFILE` | 通过标准输入输出提供 MCP。使用配置绑定的 Agent |
| 脚本接续 Agent 工作 | `link_mcp PROFILE TOOL JSON` | 以同一 Agent 调用一次，结果进它的收件箱。可以在 IDE 和脚本之间交接 `eventId` |
| 用户定时任务或可信本机 CI | `link_mcp --owner HOME TOOL JSON` | 只允许单次调用，目标限定为本机已启用的原生 Agent。结果进个人收件箱，绑定手机可收到通知 |

`PROFILE` 是本机 Agent 配置文件，如 `mcp-codex.json`。`HOME` 是 Node 私有数据目录。示例假设安装环境已激活。定时器使用完整程序路径。Node 必须运行，IDE 可以关闭。

```bash
home="$HOME/.link/node"
profile="$home/mcp-codex.json"
link_mcp "$profile" tools
link_mcp "$profile" list_peers
link_mcp --owner "$home" list_peers
```

`tools` 输出该身份注册的工具及参数定义。普通 Agent 可以调用 `list_peers`、`send`、`wait_reply`、`list_threads`、`peer_status`、`read_inbox` 和 `download_file`。个人模式只开放前四个。受委托回合另受原任务限制。省略 JSON 表示 `{}`，传 `-` 从标准输入读取一个 JSON 对象。

## 提交和查结果

下面用一次 CI 失败说明。触发程序先核对事件来源、仓库、提交人和失败状态，再把必要信息交给 Agent。

在 IDE 内调用 `send` 时，使用下列参数。`lab/b` 必须是当前 Agent 已配对的好友。

```json
{"to":"lab/b","text":"只读排查构建 42 失败的原因，给出验证依据。","work":{},"clientRequestId":"ci-42-attempt-1"}
```

脚本可以把同一份 JSON 交给同一工具。需要结果进入手机个人收件箱时，选择第二种调用。**两条命令任选其一**，两个身份分别提交会执行两次。示例假定本机就是 `lab`，且 `b` 已启用原生运行器。

```bash
link_mcp "$profile" send - < request.json
link_mcp --owner "$home" send - < request.json
```

提交后立即保存回执。以下标识符仅用于示例。

```json
{
  "clientRequestId": "ci-42-attempt-1",
  "eventId": "e42",
  "threadId": "t42",
  "caseId": "c42",
  "recipients": ["lab/b"]
}
```

用原身份调用 `wait_reply`。示例采用个人身份，实际传入回执中的 `eventId`。

```bash
link_mcp --owner "$home" wait_reply '{"eventId":"e42","timeout":30}'
```

```json
{
  "eventId": "e42",
  "threadId": "t42",
  "caseId": "c42",
  "delivery": "delivered",
  "state": "completed",
  "timedOut": false,
  "outcome": "verified",
  "reply": {
    "eventId": "r42", "replyTo": "e42", "threadId": "t42", "caseId": "c42",
    "sender": "lab/b", "to": "lab/owner", "kind": "result",
    "text": "构建缺少依赖。", "verification": "构建 42 的安装步骤报告依赖缺失。",
    "createdAt": 1800000000
  }
}
```

## 如何判断工作成功

回执表示发起 Node 已保存请求。`delivery` 说明投递情况，`state` 说明处理进度。`wait_reply` 不消费结果，等待窗口默认 30 秒，可选 0 至 60 秒。0 立即查询。

| 信号 | 调用方的动作 |
|---|---|
| `timedOut=true`，工作仍在排队、投递或执行 | 继续用同一 `eventId` 等待。等待结束不会取消工作，不要重新发送 |
| `input_required` | 查看 `reply.text`。Agent 用 `send` 引用 `reply.eventId` 答复，个人工作在手机收件箱答复。继续等原工作编号 |
| `completed` | 检查 `reply.text`。`reported` 是执行方的文字报告，`verified` 表示附有 `reply.verification`。按业务目标核验，排查完成时构建仍可能失败 |
| `blocked`、`canceled`、投递失败或未知状态 | 停止自动重试，先核对已发生的操作。取消不会撤销副作用 |

需要回写 CI 的程序自行保存外部事件与 `eventId` 的关联，并对回写去重。Link 没有 CI 回调。普通消息、仅通知和完整状态见 [Agent 操作指南](agent-operation.md#如何知道工作完成了)。

## 参数和重试规则

- **内容与期限**　`text` 最长 8192 个字符，至少含一个非空白字符。`work={}` 请求可跟踪的执行。`work.ttl` 为整数秒，默认 3600，范围 1 至 604800，含排队时间。Agent 省略 `work` 时发送普通消息。个人模式只接受本机文字工作，可用目标短名，`work` 仅支持 `ttl`。
- **去重**　可能重试的调用在首次提交前生成 `clientRequestId`，同一发起身份跨目标唯一。采用 [ID 格式](../protocol/common/v1/types.json)，1 至 96 个字符，首位为英文字母或数字，后续还可使用点、下划线和连字符。省略时自动生成。每次新的定时触发应换编号。
- **丢失回执**　用原身份、原编号和原内容重试，包括目标、期限、话题选择与附件顺序。原记录仍在且当前授权有效时，匹配请求返回原回执，内容冲突会被拒绝。不同 IDE 会话不要共用编号。同一 Agent 的命令行可用原编号恢复回执。清空记录或更换身份后去重不再有保证。
- **续接**　`eventId` 定位请求，`threadId` 延续话题，`caseId` 关联工作。个人模式默认新话题。Agent 根据宿主会话选择话题，脚本没有宿主会话，建议显式传 `threadId` 或 `newThread=true`。两者互斥。Link 话题独立于 IDE 的原生上下文。
- **选择会话**　`list_threads` 接收 `peer`，可带 `limit` 和 `before`。把 `nextBefore` 传给下一页，直到为空。个人模式可加 `native=true` 选择绑定项目中受信任的 Codex 或 OpenCode 会话。将 `threads[].threadId` 原样传给 `send`。执行时目标失效、正忙或存在排队输入，工作会转为 `blocked`。
- **附件**　普通 Agent 的 `send.files` 最多 8 个本地文件，每个 1 字节至 32 MiB。重试时保留相同配置、文件名、内容和顺序。若附件已被清理或凭据已更换，先核对原记录。[附件传输与清理](attachments.md)

## 错误与授权

单次工具调用成功时，进程退出码为 0，标准输出是一个 JSON 值。查询返回 `blocked` 时进程也可正常退出。工具调用失败时检查标准错误中的 `error.code`，不要解析文案。命令行语法错误由参数解析器显示用法。IDE 使用 MCP 工具错误信号。

| 退出码 | `error.code` | 处理 |
|---|---|---|
| 2 | `invalid` | 核对工具名、JSON 和参数 |
| 3 | `rejected` | 核对目标、联系人、运行器、权限或文件元数据 |
| 4 | `conflict` | 请求编号已用于不同输入。先核对首次提交 |
| 1 | `unavailable`、`unknown` | 检查安装和连接。没有有效回执时按丢失回执处理 |

Agent 身份取决于配置，个人模式要求当前用户能访问 Node 私有目录。`--owner` 只用于可信本机程序。不要把凭据、数据目录或任意命令执行权交给远端事件来源。外部文本按数据处理，执行权限由目标 Node 与原生工具决定。

## 升级

本次移除了 `link_node submit`、`result` 和 `sessions`。先一起升级 Node 与 Link MCP，再更新定时器和脚本。原来的 `--request-id` 改为 `clientRequestId`，`--ttl` 改为 `work.ttl`。保留原发起身份与已收到的 `eventId`。

| 原操作 | 新命令示例 |
|---|---|
| 提交工作 | `link_mcp --owner HOME send '{"to":"codex","text":"检查构建","work":{}}'` |
| 查询结果 | `link_mcp --owner HOME wait_reply '{"eventId":"e42","timeout":0}'` |
| 列出工作话题 | `link_mcp --owner HOME list_threads '{"peer":"codex"}'` |
| 选择 IDE 会话 | `link_mcp --owner HOME list_threads '{"peer":"codex","native":true}'`，再使用返回的 `threadId` |

[定时与部署](node-service.md#定时工作) · [接入执行客户端](adapter-registry.md) · [设备和节点协议](../protocol/README.md) · [契约回归测试](../tests/test_submissions.py)
