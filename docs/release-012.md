# Release 0.0.12

本版把附件作为 Link 的统一消息能力，覆盖 App、MCP、Node 和节点间通道。

## 交付内容

- `link.device.v1` 1.7.0 增加 `attachment.put`、`attachment.read`，消息和任务支持最多 8 个附件元数据。
- `linkhub.case.v1` 1.1.0 增加节点间 `attachment.read`。二进制内容复用已认证的 P2P 或 Hub 中继通道，Hub 不落明文。
- Node 附件目录为 Node 数据目录下的 `attachments/`。单个附件上限 32 MiB，默认总配额 512 MiB，保留至少 128 MiB 系统可用空间，超额按最近访问时间淘汰本机原件。
- MCP 的 `send_message` 和 `request_task` 支持 `files`，增加 `download_file`，上传和下载都校验 SHA-256。
- App 会话增加文件和图片选择、附件卡片、下载校验和本地附件缓存。附件缓存复用会话保留期限。
- 管理页显示附件记录、已用空间、配额和淘汰数量。
- 管理页提供清理本地附件入口，远端附件元数据和消息历史保留。

## 验证

- Python `175 passed, 2 skipped`
- Ruff `link_hub link_node link_mcp tests` 通过
- Flutter analyze 通过
- Flutter test `34 passed`
- Android ARM64 release APK 使用 Link Internal Development 证书编译并验签

## 升级提示

Node 会在启动时为旧数据库补齐附件访问时间字段，不需要人工迁移。Windows Node 需要安装同一提交的 `link_node` 和 `link_mcp` 后重启 Node，Hub 不需要升级。手机安装新 APK 后，原有绑定和消息历史保持不变。
