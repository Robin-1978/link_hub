# Link App 0.0.36

这次把首页信息架构收敛为工作台和节点两个主 Tab。

- 移除独立的「会话」Tab，避免把普通聊天误认为开发入口。
- 工作台承载待处理事项、Agent 卡片、聊天入口和 workspace/session 开发入口。
- 开发页继续承载 Codex/OpenCode 原生开发输出，普通消息只作为 Agent/session 内的协作事件。
- 节点 Tab 保留绑定、连接、缓存和节点设置。
- 开发页的紧凑标题和按需显示队列摘要继续保留。

验收包含 Flutter 应用测试和 Android ARM64 Release 构建。
