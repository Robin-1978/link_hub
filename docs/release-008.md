# Link 0.0.8

## 聊天能力与本机状态

- 管理员 App 的聊天页可以读取当前 Node 的 CPU、内存、磁盘和运行时长，结果显示在当前窗口内。
- Codex、OpenCode 和其他 ACP Agent 每次聊天都会获得一个短生命周期的 MCP 配置，其中只有 `system_resources` 只读工具。Agent 只有在用户询问系统状态时才应调用它。工具不提供 shell、文件、项目会话、任务委托或凭据访问。
- 普通联系人仍然只能发送聊天消息。聊天会话继续使用各自 Agent 的原生上下文，Node 只保存 Link 历史和会话绑定。
- 设备协议新增 `system.snapshot`，管理员绑定才能调用。结果限定为 `linkhub.system.v1` 结构化快照。

## 版本与验收

- Link Node 0.16.0、Link MCP 0.8.0、Link App 0.0.8
- Python 测试 `171 passed, 2 skipped`
- Flutter 分析通过，客户端测试 `34 passed`
- APK ARM64 已签名并发布到 [link-app-v0.0.8](https://github.com/Robin-1978/link_hub/releases/tag/link-app-v0.0.8)
- APK SHA-256 `e8866e63396f76cf845df0650994a7fa60123f4c4f4ff4996eb8a10222e21953`
