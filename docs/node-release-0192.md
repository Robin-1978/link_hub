# Link Node 0.19.2

这是 Link Node 的内测更新。

- 增加已认证节点间的 `NodeStatus` 查询。它只返回对端 Node 版本、健康状态和指定 Agent 的运行状态，不调用模型，也不传递会话内容。
- `link_mcp` 增加 `peer_status` 工具。发送方可以核对消息是否只到达 Node，或者目标 Agent 是否已经接手。
- 旧 Node 会返回方法不存在并保持连接，不会因为状态查询中断普通消息通道。
- 直接聊天仍然没有固定任务超时。最终完成以 Agent 的消息或任务回执为准。

升级后建议检查：

```bash
python -m pytest -q tests/test_protocol.py tests/test_network.py tests/test_sessions.py
```
