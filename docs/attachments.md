# Link 附件设计

附件是消息的独立二进制内容。消息事件只携带附件元数据，包含不透明编号、文件名、MIME 类型、字节数和 SHA-256。Hub 只匹配通道并转发加密帧，不保存附件明文。

## 存储边界

- Node 在私有 `attachments/` 目录保存本机上传完成的原件，SQLite `attachments` 表保存归属、收发地址、状态和关联事件。
- 单个附件上限为 32 MiB，分片上限为 64 KiB。上传先写 `.part`，最终哈希匹配后原子改名为 `.blob`。
- 未完成的 `.part` 超过一天会自动删除。完整原件跟随 Node 的事件历史保留，管理员可以在 Node 管理页看到统计并点「清理」删除本地原件。清理只保留历史元数据，不能恢复已经删除的文件。
- Node 默认附件配额为 512 MiB，且保留至少 128 MiB 的系统可用空间。新上传需要空间时，Node 按最近访问时间淘汰最旧的本机 `.blob`，只保留事件元数据并在管理页标记已淘汰。原始事件不会被删除，之后可从发送方重新发送。
- 接收 Node 只保存远端附件元数据。下载时通过已经认证的 Node 通道按偏移读取，优先 P2P，失败回到 Hub 中继。
- App 下载副本放在系统分配的私有目录，并复用本地缓存保留天数。关闭或清空本地缓存会删除副本，不会删除 Node 原件。

## 入口

- App 会话输入栏用回形针选择文件或图片。消息卡片显示名称、类型和大小，点下载后校验长度和 SHA-256。
- MCP 的 `send` 接受 `files` 路径列表，普通消息和工作请求使用同一入口。接收 Agent 用 `download_file(attachment_id, path)` 保存附件并校验。
- Agent 间事件通过 `SendMessage` 携带元数据，内容读取使用 `attachment.read`。Node 与设备使用 `attachment.put`、`attachment.read`。

## APP 与原生开发会话

APP 的普通会话支持双向附件。APP 上传后，Node 将附件元数据写入消息并按需转发。Agent 通过 Link MCP 的 `download_file` 读取，回复时用 `send(files=[...])` 返回，APP 再通过 `attachment.read` 分片下载并校验。

APP 的「开发」页面直接驱动 Node 上选定的 Codex 或 OpenCode 会话。APP 上传的文件会先由 Node 校验并复制到项目目录的 `.link/attachments/`，原生 Agent 可以用自己的文件和图片工具处理。开发页面的原生输出目前只同步文本、进度和 diff，不会自动把工作区任意文件打包回传。需要把生成文件交给手机时，由该 Agent 通过已配置的 Link MCP `send(files=[...])` 发到 APP 普通会话，或继续在电脑上使用原生文件工具。

附件不进入模型上下文。Agent 根据事件中的元数据调用通用 `download_file` 拉到当前工作目录，再使用 Codex、OpenCode 或其他原生文件、图片、压缩包和代码工具处理。是否读取由自身运行器和本机文件权限决定，Link 不替 Agent 解析文件。
