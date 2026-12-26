# 个人设备接入与验证

[协议定义](../protocol/device/v1/README.md) · [OpenRPC](../protocol/device/v1/openrpc.json) · [报文示例](../protocol/examples/device-v1.json) · [操作步骤](../README.md#给个人设备授权) · [连接与故障恢复](connectivity.md#远程设备通道) · [权限边界](link-node.md#本机与远程管理接口) · [互通测试](../tests/test_devices.py)

| 项目 | 支持范围 |
|---|---|
| 服务端 | `link_node` 0.17.0、`link_hub` 0.4.0。设备协议从 Node 0.7.0 和 Hub 0.3.0 起可用 |
| 当前可用 | 本机网页或终端扫码授权、节点管理、身份切换、联系人审批、设备撤销、状态订阅、按游标增量更新消息与回执、单聊会话选择与新建、统一消息或工作发送、查询协作记录、管理员读取受控本机资源快照 |
| 当前限制 | 每条绑定同时一个会话。App 0.0.12 与 Node 0.17.0 能自动直连，首次建连仍依赖 Hub。开发会话由 Node 解析本机项目和原生会话，手机只持有不透明选择编号。支持当前开发会话内的命令审批、问题回复、实时进度和下一条指令的模型选择。系统提权仍需在电脑处理。支持经过节点认证的文件和图片附件分片传输 |
| 客户端 | [Android 应用](../link_app/README.md)、[Dart 互通测试](../tests/test_app.py)、[Python 设备测试](../tests/test_devices.py) |

## 先跑通一条设备连接

在仓库根目录激活 Python 3.10 及以上版本的虚拟环境，然后运行以下命令。

```bash
python -m pip install ./link_hub ./link_node pytest pytest-asyncio
python -m pytest -q tests/test_devices.py
```

测试会临时创建证书、Hub、节点和设备，不调用模型。要查看所有者界面，运行 `python examples/console.py`，打开终端打印的本机链接，选择「绑定 App」。临时演示使用回环地址，外部设备无法通过该地址接入。

### 只绑定一个节点，向另一个节点委托任务

```bash
python -m pytest -q tests/test_devices.py -k only_one_device_binding
```

| 步骤 | 预期结果 |
|---|---|
| 将设备绑定到 `east/robin`，向 `west/bot` 请求计数 | 双方已是联系人。West 尚未授权 `count`，投递状态变为 `rejected` |
| West 单独允许该能力，再发起一项新任务 | West 启动本地[计数程序](../examples/count.py)。测试设备断开后，East 仍能收到追问 |
| 设备重连，读取协作记录并回复 `Link Hub` | 运行器接续任务，结果为 `8 characters`。West 全程没有绑定该设备 |

## 开发客户端

| 步骤 | 参考 |
|---|---|
| 选择本机身份，解释凭据用途 | [授权边界](../protocol/device/v1/README.md#谁在授权) |
| 扫描绑定码，连接 Hub，核对指纹 | [绑定与重连](../protocol/device/v1/README.md#绑定与重连) |
| 获取快照，订阅刷新，查询消息和提交任务 | [接口与同步](../protocol/device/v1/README.md#接口与同步) |
| 用相同报文检查不同语言的实现 | [协议目录与验证方法](../protocol/README.md) |
