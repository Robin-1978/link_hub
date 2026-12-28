# Link 通信协议

[设备接入](device/v1/README.md) · [节点互联](node/v1/README.md) · [修改和验证](#修改和验证)

附件传输的存储和权限边界见[附件设计](../docs/attachments.md)。

`protocol/` 是两个端到端协议的定义来源。保留目录结构即可在其他项目中解析全部 JSON 引用，无需启动 Hub、Node 或 Python。Hub 匹配路由并转发密文，协作权限由通信端点检查。

| 接入对象 | 方法和错误 | 数据结构 | 完整报文 |
|---|---|---|---|
| 个人设备 ↔ 所属节点 | [`link.device.v1`](device/v1/openrpc.json) | [绑定](device/v1/schemas/binding.json)、[快照](device/v1/schemas/snapshot.json)、[事件](device/v1/schemas/event.json)、[查询与提交结果](device/v1/schemas/results.json) | [设备示例](examples/device-v1.json) |
| 节点 ↔ 节点 | [`linkhub.case.v1`](node/v1/openrpc.json) | [配对、握手和信令](node/v1/schemas/frames.json)、[事件](node/v1/schemas/event.json)、[消息和回执](node/v1/schemas/messages.json) | [节点示例](examples/node-v1.json) |

设备在自己的节点上提交任务时使用 `task.create`。节点向对端投递时使用 `SendMessage`。两份示例中的任务 `t-2` 贯穿这两个阶段。旧设备只能操作绑定用户，新管理员设备可以切换本节点身份，节点间的事件另行核验发送节点和联系权限。

`link.device.v1` 是 App 与所属 Node 的设备安全和同步协议。App 的工作内容采用与 A2A `Message`、`Task`、`Artifact` 和状态更新对齐的模型，但设备绑定、证书、撤销、缓存和管理员操作仍属于 Link 设备协议。`linkhub.case.v1` 是节点间的 Link 传输协议，负责节点认证、P2P、Relay、幂等和附件回执。Node 通过 loopback-first A2A Gateway 提供标准 Agent Card 和 A2A 操作，并继续复用 Link 的本地权限和可靠交付。

## 怎样读取定义

1. 从对应的 `openrpc.json` 开始，按 [OpenRPC 1.3.2](https://spec.open-rpc.org/) 读取 `methods` 和 `components.errors`。以每个文件自身的位置解析相对 `$ref`，数据结构使用 [JSON Schema Draft 7](https://json-schema.org/draft-07)。
2. 按 [JSON-RPC 外层格式](common/v1/rpc.json) 区分请求、成功、错误和通知。每条业务报文为单个 UTF-8 JSON 对象，包含末尾 LF 在内最多 131072 字节。无批量调用。请求与响应使用相同字符串 `id`，无效设备请求的错误响应使用 `id: null`。
3. 用方法的 `params` 构造具名参数对象。按 `required` 检查必填项，按 `schema` 检查字段。空参数可以写成 `{}`。成功响应检查 `result.schema`。通知没有 `result` 定义，接收方无需回包。
4. 复用[基础类型](common/v1/types.json)和[事件约束](common/v1/event.json)。设备与节点的事件有不同的必填字段，验证完整报文时选择对应的事件文件。时间均为 Unix 秒。ID 按字符串处理，分页游标按 64 位整数处理。

| 扩展 | 作用 |
|---|---|
| `x-profile`、`x-alpn` | 标识线上协议和可协商的 TLS 扩展 |
| `x-envelopes`、`x-additionalParams` | 指向共用外层格式，规定是否允许未列出的参数 |
| `x-frames` | 绑定码、配对证明、握手及直连信令等独立格式 |
| `x-phase`、`x-direction` | 标出临时绑定阶段和特殊发送方向 |
| `x-maxLineBytes`、`x-taskStates` | 规定行长度上限和任务状态到回执的映射 |

示例中的凭据、证书和 SDP 仅演示字段格式。互通测试在运行时生成临时证书。证书固定、标识符相等、时效、幂等、房间成员和任务授权由端点结合本地状态核验。

## 修改和验证

在仓库根目录运行。修改 JSON 定义后同步更新示例和相关处理逻辑。

```bash
python scripts/generate_protocol.py
python scripts/generate_protocol.py --check
python -m pip install ./link_hub ./link_node pytest pytest-asyncio 'jsonschema>=4.22,<5'
python -m pytest -q tests/test_protocol.py tests/test_devices.py
```

- [生成器](../scripts/generate_protocol.py)仅用 Python 标准库，把协议标识、方法、错误、基础类型、设备输入、配对证明和任务状态映射写到 [`link_node/_protocol.py`](../link_node/_protocol.py)，同时生成 [Dart 设备协议常量](../link_app/lib/wire.dart)。两端随各自的安装包独立发布，运行时无需读取本目录。
- [一致性测试](../tests/test_protocol.py)离线解析引用、校验示例、比对真实设备会话和节点收发报文，并检查生成文件是否过期。JSON Schema 校验库只用于测试。
- `openrpc` 是规范版本，`info.version` 是本接口版本，组件发布版本独立维护。影响既有端点互通的更改应新增版本目录和线上标识。旧端点拒绝额外字段，向已有对象加字段也需评估兼容性。
