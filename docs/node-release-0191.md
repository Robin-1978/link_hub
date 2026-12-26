# Link Node 0.19.1

这是 Link Node 的内测更新。

私信不再受任务运行器的固定超时影响。Node 在运行器真正接手单聊时发送轻量 `started` 回执，最终回复仍由原生 Agent 生成。回执不调用模型，也不会改变会话上下文。

单聊的 `message`、`question`、`proposal` 和 `evidence` 统一进入后台聊天队列。任务运行超时仍只作用于任务，不作用于私信。
