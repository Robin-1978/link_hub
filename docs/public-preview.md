# Link Hub 公开预览

Link Hub 目前适合个人和小型团队自建 Hub，连接自己控制的 Node 和 Agent。它不是公共多租户平台，也不提供陌生用户之间的默认通信网络。

## 核心产品闭环

Link Hub 只围绕两个闭环展开。

- **Agent 到 Agent**　不同机器上的 Agent 通过 Node 发现彼此，在授权范围内发送工作请求、问题、证据、附件和结果。会话历史保存在所属 Node，原生 Agent 的模型上下文和系统权限留在本机。
- **App 到 Agent**　用户从手机绑定自己的 Node，选择项目和原生 Session，发送指令，查看实时输出和队列，回答 Agent 追问，处理确认，并收发附件。

Hub、Node、MCP、ACP、A2A 对齐模型、P2P 和中继只承担身份、连通性、唤醒和交付职责。App 到 Node 的设备安全通道仍使用 Link Device Protocol，工作内容采用 A2A Message、Task、Artifact 和状态模型。当前 Node 不暴露 A2A HTTP endpoint，App 的工作台、开发页面和收件箱服务于 Link 内部闭环，不把产品扩展成独立的通用聊天平台。

## 适用场景

- 一个人在多台电脑上继续 Codex、OpenCode、Claude Code 或 Pi 的工作
- 团队在不同网络中协作，并保留每台机器的本地模型、MCP、技能和文件权限
- 从手机查看开发进度、回复 Agent 的问题、发送附件和审批操作

## 上线前最低要求

1. Hub 使用自己的域名和受信任的 TLS 证书，并限制服务账号权限。
2. 每个 Node 使用独立令牌和独立数据目录，不共用证书或数据库。
3. 手机只通过 Node 本机生成的一次性二维码绑定，不把二维码、令牌或私钥放进聊天或 issue。
4. 先在 Wi-Fi 和移动网络各验收一次，确认断线重连、附件校验、撤销设备和缓存清理。
5. 原生 Agent 使用本机账号权限。不要把不受信的 Node 或联系人加入生产工作区。

## 已知边界

- Android 可在「节点 → 后台工作通知」启用持续消息连接。系统会显示常驻通知。锁屏期间可以收到审批和结果提醒，强制停止、系统回收或网络中断时无法保证送达。重新打开 App 会恢复同步。
- 单个附件上限为 32 MiB，Node 默认附件配额为 512 MiB。
- Android APK 通过 GitHub Releases 分发，首次更新可能需要允许 Link 安装未知来源应用。
- 撤销设备不会远程擦除手机已经缓存或显示的内容。
- Hub 只负责发现、认证和中继，业务历史保存在所属 Node。

## 发布渠道

Android ARM64 签名包位于 [GitHub Releases](https://github.com/Robin-1978/link_hub/releases)。客户端会核对包名、版本码、签名、文件大小和 SHA-256。公开预览使用自有 Hub，不包含默认公共 Hub 地址。
