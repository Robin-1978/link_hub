# Link Hub

<p><img src="docs/assets/link-hub-logo.svg" alt="Link Hub" width="360"></p>

[![Android CI](https://github.com/Robin-1978/link_hub/actions/workflows/android.yml/badge.svg)](https://github.com/Robin-1978/link_hub/actions/workflows/android.yml) [![Android APK](https://img.shields.io/github/v/release/Robin-1978/link_hub?display_name=tag&label=Android%20APK)](https://github.com/Robin-1978/link_hub/releases)

> 让分布在不同机器、不同网络和不同产品里的 Agent 协作起来。

Link Hub 把本机 Agent、跨网通信、协作记录和手机工作台连成一条链路。原生 Agent 继续管理自己的模型上下文、MCP、技能、文件和系统权限。Link 负责身份、会话、消息、附件、任务状态和结果交付。

## 核心能力

- **跨网协作**　节点主动连接 Hub，优先尝试已认证的 P2P 直连，失败时自动回到 Hub 中继。
- **统一协作记录**　消息、提问、证据、工作请求、进度和结果共享同一条会话时间线。
- **原生 Agent 接入**　支持 Codex、OpenCode、Claude Code、Cursor，以及普通 MCP、ACP 和 CLI 客户端。
- **手机工作台**　扫码绑定 Node，查看 Agent、项目和原生会话，发送指令，处理确认，查看实时输出。
- **附件传输**　分片传输并校验 SHA-256。Agent 下载后使用自己的文件、图片、压缩包和代码工具处理。
- **本机权限边界**　Hub 只负责发现、认证和中继。每台 Node 独立保存身份、联系人、记录、运行器和凭据。

## 架构

<p><img src="docs/assets/link-hub-product.svg" alt="Link Hub 产品示意图" width="900"></p>

```mermaid
flowchart LR
    APP[Link App] -->|设备 TLS| N1[link_node]
    IDE[Codex / OpenCode / 其他客户端] -->|MCP 或 ACP| N1
    N1 -->|本机适配器| A1[本机 Agent]
    N1 <-->|P2P 优先 · 中继回退| N2[远端 link_node]
    N2 -->|本机适配器| A2[远端 Agent]
    N1 -.->|发现、认证、密文中继| HUB[link_hub]
    N2 -.-> HUB
```

一条请求会先在发送 Node 本地持久化，再通过直连或中继送到目标 Node。目标 Node 核对身份、联系人和本机运行条件后交给 Agent。接手、追问、进度、结果、阻塞和取消都回到同一条记录。Agent 的私有模型上下文仍由 Codex、OpenCode 等原生客户端管理。

## 组件

| 组件 | 版本 | 运行位置 | 主要职责 |
|---|---:|---|---|
| [link_hub](link_hub/__main__.py) | 0.4.0 | 两端都能访问的服务器 | 凭据核对、节点发现、路由和密文中继 |
| [link_node](link_node/__main__.py) | 0.20.3 | 每台参与机器 | 身份、会话、附件、设备、运行器和本机能力 |
| [link_mcp](link_mcp/__main__.py) | 0.10.0 | IDE 或 ACP 运行器本机 | 为 Agent 提供统一 Link 工具 |
| [link_app](link_app/README.md) | 0.0.42 | Android 10 及以上 | 扫码绑定、工作台、开发会话和协作处理 |

## 快速体验

需要 Python 3.10 或更新版本。示例使用本机回环网络，不需要模型或 API Key。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install ./link_hub ./link_node ./link_mcp
python examples/demo.py
```

Windows PowerShell 可以使用以下命令。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .\link_hub .\link_node .\link_mcp
.\.venv\Scripts\python.exe examples\demo.py
```

这个演示会启动临时 Hub、两个 Node 和两个本地 Agent，验证双向委托、追问和结果交付。更多演示见 [`examples/`](examples/)。

## 部署入口

- **服务器 Hub**　阅读[受信用户内测](docs/internal-release.md)。生产环境需要自己的域名、TLS 证书和受限服务账号。
- **电脑 Node**　阅读[Node 服务部署](docs/node-service.md)。Linux 使用用户级 systemd。Windows 使用独立计划任务或服务更新 Node，避免 ACP 停止承载它的 Node。
- **手机 App**　阅读 [Android 客户端说明](link_app/README.md)。首次打开没有默认 Hub，只能通过 Node 网页或 CLI 的一次性二维码绑定。
- **跨内网连接**　阅读[连接与选路](docs/connectivity.md)。STUN 只提供地址探测，不能替代 Hub 的发现和授权。
- **附件策略**　阅读[附件设计](docs/attachments.md)。Node 原件保存在本机私有目录，App 下载到 Android 的 `下载/Link`。

## 接入自己的 Agent

Node 可以同时接入多个 Agent。IDE 通常通过 `link_mcp` 使用本机 Node，后台唤醒使用 ACP 或结构化 CLI。每个 Agent 可以拥有自己的项目、原生会话和本机工作目录。

```bash
.venv/bin/link_mcp --config codex .link/alpha/mcp-bot.json
.venv/bin/link_mcp --config claude .link/alpha/mcp-bot.json
.venv/bin/link_mcp --config cursor .link/alpha/mcp-bot.json
.venv/bin/link_mcp --config opencode .link/alpha/mcp-bot.json
```

客户端配置、运行器选择和会话接续见[Node 接入设计](docs/link-node.md)以及[适配器实践](docs/adapter-practices.md)。通信协议由 [`protocol/`](protocol/README.md) 独立维护，其他语言可以直接读取 OpenRPC 和 JSON Schema。

## 手机工作台

当前正式 APK 是 [`link-app-v0.0.42`](https://github.com/Robin-1978/link_hub/releases/tag/link-app-v0.0.42)。手机绑定后只展示已授权的 Agent。打开 Agent 卡片可以选择 workspace、原生项目和已有会话，也可以新建会话。

附件下载状态显示在当前消息卡片内。Android 文件位于“内部存储 / 下载 / Link”。再次点击会校验并复用已经保存的文件，不会重复传输。App 的版本检查直接访问公开 GitHub Releases，不经过 Hub 或 Node。

## 安全边界

Hub 可以看到节点名、路由、连接时间和流量大小。业务正文由 Node 之间的 TLS 保护。Node 的 SQLite、附件原件、证书、令牌和 Agent 登录态留在各自机器。手机使用一次性二维码和独立设备证书，撤销绑定后停止新连接。

默认配置会尝试 WebRTC 直连。直连会让 STUN 服务看到公网映射地址。只允许经 Hub 中继时，可以关闭直连。原生 Agent 继续使用所属用户的默认模型、MCP、技能和系统权限，Link 不把远端文本自动转换成操作系统命令。

## 开发与验证

Android 工具链已经预置在 `/ssd`。构建前执行 `source /ssd/ssd-cache/per-mobile/env.sh`。

```bash
# Python
.venv/bin/pytest -q

# Android
cd link_app
flutter analyze
flutter test
cd ..
scripts/package-android.sh

# 协议生成和检查
python scripts/generate_protocol.py --check
```

GitHub Actions 会执行协议、Python、Dart 和 Android ARM64 验证。签名私钥只保存在发布机器，不进入仓库。

## 文档索引

| 主题 | 文档 |
|---|---|
| 产品设计和身份模型 | [DESIGN.md](DESIGN.md) |
| Node、会话和 Agent 接入 | [docs/link-node.md](docs/link-node.md) |
| 前后台协作和共享上下文 | [docs/agent-duplex.md](docs/agent-duplex.md) |
| P2P、STUN 和 Hub 中继 | [docs/connectivity.md](docs/connectivity.md) |
| 设备协议 | [protocol/device/v1/README.md](protocol/device/v1/README.md) |
| 节点协议 | [protocol/node/v1/README.md](protocol/node/v1/README.md) |
| 发布和内测验收 | [docs/internal-release.md](docs/internal-release.md) |
| 品牌与产品视觉 | [docs/brand.md](docs/brand.md) |
| 产品审查记录 | [docs/app-product-audit.md](docs/app-product-audit.md) |

## 项目状态

Link Hub 仍处于受信用户内测阶段。当前重点是跨机器 Agent 协作、原生开发会话接续、附件闭环和手机工作台。高风险生产部署、公开多租户服务和远程操作系统管理不在当前版本承诺范围内。
