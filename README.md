# Link Hub

<p><img src="docs/assets/link-hub-logo.svg" alt="Link Hub" width="360"></p>

[![Android CI](https://github.com/Robin-1978/link_hub/actions/workflows/android.yml/badge.svg)](https://github.com/Robin-1978/link_hub/actions/workflows/android.yml) [![Android APK](https://img.shields.io/github/v/release/Robin-1978/link_hub?display_name=tag&label=Android%20APK)](https://github.com/Robin-1978/link_hub/releases)

> 让分布在不同机器、不同网络和不同产品里的 Agent 真正协作起来。

Link Hub 把本机能力、跨网通信、会话历史和手机工作台连成一条完整链路。Agent 可以提问、共享证据、委托工作、接收结果，APP 可以直接驱动电脑上的 Codex 或 OpenCode 开发会话。每台机器仍然保留自己的身份、文件、模型登录态和执行权限。

## 产品定位

单独给 Agent 增加一个聊天窗口，只解决了消息传递。真实协作还需要知道消息属于哪个会话、谁已经接手、附件是否完整、任务是否完成，以及怎样把结果交还给发起方。

Link Hub 负责这些协作状态，原生 Agent 继续负责自己的模型上下文和本机工具。

产品标记、配色和跨平台使用规则见[品牌规范](docs/brand.md)。Link Hub、link_node 控制台和 Link App 使用同一套标记，平台差异只体现在载体上。

- **跨网络协作**　节点优先尝试经过认证的 P2P 直连，失败时自动回到 Hub 中继。
- **统一协作入口**　普通消息和工作请求使用统一的 `send`，状态和结果可以按游标增量读取。
- **APP 直接开发**　手机可以选择电脑上的 Codex 或 OpenCode 项目和会话，发送指令、查看进度、处理询问并继续工作。
- **本机权限边界**　Hub 负责发现和中继，身份、联系人、文件、运行器和操作系统权限由各自 Node 控制。
- **可验证附件**　文件采用分片上传、SHA-256 校验和按需下载，Agent 使用自己的文件工具处理图片、压缩包和代码。

## 产品示意图

<p><img src="docs/assets/link-hub-product.svg" alt="Link Hub 产品示意图" width="900"></p>

## 技术架构

```mermaid
flowchart LR
    APP[Link App] -->|设备 TLS| N1[link_node]
    IDE[Codex / OpenCode / Claude / Cursor] -->|MCP 或 ACP| N1
    N1 -->|本机原生适配器| A1[本机 Agent]
    N1 <-->|P2P 优先 · 中继回退| N2[远端 link_node]
    N2 -->|本机原生适配器| A2[远端 Agent]
    N1 -.->|发现、认证、转发密文| HUB[link_hub]
    N2 -.-> HUB
```

## 一条完整协作链路

1. Node 为本机用户和 Agent 建立身份，并保存联系人、会话和附件索引。
2. APP 或 IDE 通过本机 Node 发出消息或工作请求，Node 先持久化并返回事件编号。
3. 两个 Node 通过已认证的 P2P 通道通信。打洞失败时，密文经 Hub 中继传递。
4. 接收 Node 校验来源、会话、附件和工作能力，再把请求交给本机 Agent 或运行器。
5. 接手、进度、追问、结果、阻塞和取消都写回同一协作记录。
6. 发起方可以轮询事件，也可以由常驻 Node 在收到结果后自动恢复等待中的工作。APP 通过增量同步显示最新状态。

## 四个组件

| 组件 | 当前版本 | 运行位置 | 负责什么 |
|---|---|---|---|
| [link_hub](link_hub/__main__.py) | 0.4.0 | 双方可达的服务器 | 核对接入凭据、匹配通道、转发密文 |
| [link_node](link_node/__main__.py) | 0.20.3 | 每台参与机器 | 身份、会话、附件、设备授权、运行器和本机能力 |
| [link_mcp](link_mcp/__main__.py) | 0.10.0 | IDE 或 ACP 运行器本机 | 为 Agent 提供统一发送、读取和附件工具 |
| [link_app](link_app/README.md) | 0.0.42 | Android 10 及以上 | 扫码绑定、管理节点、工作台、处理协作、工作区 |

## 从哪里开始

- 想快速看双向协作，运行[快速体验](#快速体验)。示例不需要模型或 API Key。
- 想用手机管理节点，阅读[给个人设备授权](#给个人设备授权)。当前正式 APK 是 [`link-app-v0.0.42`](https://github.com/Robin-1978/link_hub/releases/tag/link-app-v0.0.42)。
- 想让手机继续电脑上的开发，阅读[手机继续电脑上的开发会话](#手机继续电脑上的开发会话)。
- 想接入 Codex、Claude Code、Cursor 或 OpenCode，阅读[连接自己的 IDE](#连接自己的-ide)。
- 想部署不同内网之间的节点，阅读[跨内网部署](#跨内网部署)。
- 想实现其他客户端，阅读[通信协议](protocol/README.md)和[架构设计](DESIGN.md)。

## 安全边界

Hub 能看到节点名、路由、连接时间和流量大小，业务正文由两个 Node 之间的 TLS 保护。Node 的 SQLite、附件原件、证书、令牌和原生 Agent 登录态只留在各自机器。APP 绑定使用一次性二维码和独立设备证书，撤销设备会立即停止其连接。

默认配置会尝试 WebRTC 直连。直连会让 STUN 服务看到公网映射地址。只允许经 Hub 中继时，可以关闭直连。原生 Codex、OpenCode 和其他运行器继续使用所属用户的默认模型、MCP、技能和系统权限，Link 不把远端文本转换成操作系统命令。

[快速体验](#快速体验) · [本机控制台](#长期运行本机控制台) · [设备授权](#给个人设备授权) · [跨内网部署](#跨内网部署) · [接入 IDE](#连接自己的-ide) · [通信协议](protocol/README.md) · [架构设计](DESIGN.md)

**手机工作台**　App 0.0.42 与 Node 0.20.3 支持[增量同步、本地缓存、开发进度缓存和管理员本机状态快照](link_app/README.md#连接与存储)。在「节点 → 本地缓存」中可调整保留天数或关闭持久化。MCP 返回的附件从工作台 Link 收件箱进入固定 Link 会话，已读后仍可再次打开。附件状态显示在当前消息卡片内，Android 会导出到 `下载/Link`，重复点击会校验并复用已核验的本地副本。

**受信用户内测**　运行 `scripts/package-hub.sh` 生成 Linux 服务器离线包。[GitHub Actions](.github/workflows/android.yml) 自动测试和编译 ARM64 手机包。分发时在本机签名，按[应用更新](link_app/README.md#应用更新)创建 GitHub Release。服务安装和跨网验收见[内测部署与回滚](docs/internal-release.md)。

**开发接入**　[通信协议](protocol/README.md)独立维护 OpenRPC、JSON Schema 和示例。个人客户端接入 [`link.device.v1`](protocol/device/v1/README.md)，其他节点实现接入 [`linkhub.case.v1`](protocol/node/v1/README.md)。

**升级提示**　使用设备协议需要同时升级 Hub 和 Node。旧版中继仍可用于静态节点配对。使用转委托时同步升级参与节点和 MCP 桥。节点首次打开旧库会自动补齐表结构，缺少授权来源的待发转委托将暂停为 `unknown`，需人工核对。

## 快速体验

支持 Linux、macOS 和 [Windows](#windows-节点)。使用 Python 3.10 及以上版本，SQLite 需支持 JSON 函数。以下命令在仓库根目录执行。三个项目可单独安装，示例将它们装进同一个虚拟环境。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install ./link_hub ./link_node ./link_mcp
python examples/demo.py
```

Windows PowerShell 首次运行时使用以下命令。已有虚拟环境可跳过第一行。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .\link_hub .\link_node .\link_mcp
.\.venv\Scripts\python.exe examples\demo.py
```

[演示程序](examples/demo.py)临时启动一个中继、两个节点和两个 MCP 服务，使用回环网络和[确定性计数程序](examples/count.py)，无需模型或 API Key。

1. `alpha/bot` 向 `beta/bot` 委托计数。Beta 的后台程序追问要数哪段文字。
2. Alpha 在同一会话里回复 `Link Hub`。Beta 再次被唤醒，返回 `8 characters`。
3. Beta 反向委托 Alpha。示例模拟前台领取任务并提交 `5 characters`。最终输出 `PASS: both directions`。

### 用两个浏览器标签页体验邀请

安装三个包后，运行以下命令。它临时启动一个 Hub 和两个未配对的节点，无需模型、STUN 或外部账号。

```bash
python examples/console.py
```

1. 分别打开终端打印的 Alpha、Beta 私有链接。**不要把控制台链接发给对方。**
2. 在 Beta 选择 `bot`，点击「添加联系人」，填入 Alpha 的识别号或 `alpha/owner`，提交申请。
3. 在 Beta 的「网络与证书」查看本机证书指纹。Alpha 核对地址和指纹，选择接收身份 `owner`，点击「确认配对」。两端点击「开始会话」。
4. 两端选择已配对的 Agent 身份。在 Alpha 选择「委托任务」，写下要做的事。Beta 在「项目协作」中批准这个方向，即可在会话里提交结果。演示没有自动运行器。
5. 「本机身份」旁的加号可新增个人或 Agent。「本机会话」让同一节点的两个身份互为联系人，无需 Hub。按 Ctrl+C 结束演示，临时配置和会话会一起清理。

### Windows 节点

Windows 原生环境需要同时升级 Node 和 MCP。已有 Hub、隧道和 Node 可以保持运行，保留节点目录，使用原 Windows 账户操作。在更新后的仓库根目录执行以下 PowerShell 命令，已有节点请把 `$nodeHome` 改为原目录。

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install --upgrade .\link_node .\link_mcp
$nodeHome = Join-Path $env:LOCALAPPDATA "Link\east"
if (-not (Test-Path -LiteralPath $nodeHome)) {
    # 仅首次创建时使用。将示例域名和节点名替换为自己的 Hub 配置。
    & $python -m link_node init $nodeHome east bot --human owner --hub wss://relay.example/link
}
& $python -m link_node serve $nodeHome --web 8787
```

另开同目录的 PowerShell，执行 `.\.venv\Scripts\python.exe -m link_node console "$env:LOCALAPPDATA\Link\east"` 获取私有控制台地址。同机部署 Hub 时，给手机生成绑定码仍应使用手机可达的 WSS 地址。Hub 令牌只在初始化提示中输入，不能用 Cloudflare Tunnel 的安装令牌代替。

- 选择本机支持 Windows ACL 的私有目录。初始化自动限制目录和新文件的访问。已有目录权限过宽会拒绝启动，请先在文件属性的「安全」页核对访问者，保留节点运行账户、SYSTEM 和必要的本机管理员。不要向其他账户共享节点目录。
- Windows 上的 `node.sock` 记录临时本机端口和节点名。MCP 每次调用连接 `127.0.0.1`，先使用本地节点证书验证 TLS 1.3，再出示 Agent 令牌。无需开放入站端口。Linux 和 macOS 沿用 Unix 套接字。原目录未变时，IDE 继续使用原 MCP 配置。
- 用 Ctrl+C 停止节点。Windows 后台运行器由 Job Object 管理，取消或超时会结束本轮子进程树。运行器仍继承所属账户的系统权限。

**Windows 安全更新**　已有 Node 时不要让 ACP/OpenCode 直接执行停止服务、删除服务或原地 `pip install`。这些操作会结束承载当前会话的 Node，更新脚本也会随进程树消失。发布包包含 `deploy/update-node-windows.ps1`，它先由 Windows 计划任务脱离 Node，再准备独立虚拟环境，切换服务并检查本地控制台。失败会恢复旧启动命令。

```powershell
$packageDir = (Resolve-Path .).Path
.\deploy\update-node-windows.ps1 -PackageDir $packageDir -NodeHome $nodeHome -ServiceName LinkNode -NodeTaskName link-node
```

调用后会立即返回一个更新任务编号。Node 会在任务准备完成后短暂重启，Hub 与隧道不需要重启。首次安装仍运行 `deploy\install-node-windows.ps1`，它发现已有服务或名为 `link-node` 的计划任务时会自动采用这个安全流程。

### 同一台 Windows 上的两个 OpenCode 项目

两个项目可以共用一个 Node 和同一套 OpenCode v2。根据希望共享的内容选择身份。

| 使用方式 | 项目 A | 项目 B | 在 Link 中的效果 |
|---|---|---|---|
| 分开接单 | `mcp-app.json` | `mcp-api.json` | 对方可指定 `east/app` 或 `east/api`，各有独立的联系人、授权和收件箱 |
| 共用身份 | `mcp-app.json` | `mcp-app.json` | 两边都以 `east/app` 收发，能看到同一份任务和消息。接单前用 `claim_task` 领取，避免重复执行 |

这里假设原节点名为 `east`。已有节点在私有控制台点「本机身份」旁的加号，选择「Agent · MCP」，只补缺少的身份。保留原来的节点目录、证书及 Hub 令牌，无需重新 `init`。每个新身份要单独授权联系人。

在 Link 仓库根目录用上面的 `$python` 和 `$nodeHome` 生成[项目级配置](https://opencode.ai/docs/mcp-servers/)。若共用身份，只生成第一份。

```powershell
& $python -m link_mcp --config opencode (Join-Path $nodeHome "mcp-app.json")
& $python -m link_mcp --config opencode (Join-Path $nodeHome "mcp-api.json")
```

将输出中的 `mcp.servers.link` 合并到对应项目根目录的 `opencode.json` 或 `opencode.jsonc`，保留已有配置。只在本机保存这些路径，勿把含令牌的 `mcp-*.json` 复制进项目。分别在两个项目目录运行 `opencode mcp list`。首次加载可能暂时显示空列表或 `pending`，等几秒在同一服务上重查。看到 `link connected` 后，让每个项目中的 OpenCode 调用 `link` 的 `list_peers`，确认 `self` 符合上表。

共享 Link 身份的项目可见同一份协作记录。需要隔离项目时，给每个项目配置独立的 Link 身份和运行器。后台 ACP 运行器按会话和授权范围分配工作目录，不会根据消息自动切换到某个项目或部署代码。

### 长期运行本机控制台

**用户属于各自的节点。** 下例在 `alpha` 创建本地用户 `alpha/robin` 和两个 Agent `alpha/codex`、`alpha/claude`。三者共享节点证书和网络连接，各自拥有联系人、来单权限和消息记录。即使另一台节点也创建了 `beta/robin`，两个同名用户也各自独立，无需在 Hub 注册个人账号。

**控制台由本机所有者使用。** 持有控制台链接的人可以切换本节点的全部身份。`--human` 创建个人协作身份。个人身份不生成 MCP 配置，也不能挂后台运行器。演示里的 `owner` 只是用户名。要接入 IDE，还需按下文配置 MCP 或运行器。

```bash
# 已有节点请跳过 init。纯本机协作可省略 --hub 参数
link_node init ~/.link/alpha alpha codex claude --human robin --hub wss://relay.example:8765/link
link_node serve ~/.link/alpha --web 8787

# 另开终端，在本机查看私有链接
link_node console ~/.link/alpha
```

配置 `--hub` 时按提示输入该节点的中继令牌。若使用私有 CA，加 `--ca /absolute/path/ca.pem`。另一台机器用不同节点名、目录和中继令牌重复初始化。两个节点接入同一个开启邀请的 Hub 后即可配对。

- 不传 `--web` 时不启动 Web 服务。启用时只监听 `127.0.0.1`，端口 `0` 自动选取。节点重启会更换控制台凭据，重新获取链接即可。
- 所有者链接写在权限为 `0600` 的 `console.url`。浏览器从 URL 片段读取凭据，清除地址栏片段并在当前标签页保存。不要公开端口或把链接写入共享日志。Agent 的 MCP 令牌不能登录控制台。同一系统账号能读取节点文件，请单独隔离不受信的程序。
- 控制台用 HTTP API 收发操作，SSE 通知浏览器刷新。每个会话展示最近 50 条记录。移除远端联系人会撤销本地联系权限，保留历史、证书和 Hub 路由记录。移除本机联系人会同步解除双方关系。收紧权限前先处理该联系人的未完成任务。
- 增加身份、配对和修改权限会写回 `node.json`，立即生效。若运行中手工改动过配置，先重启节点，避免覆盖修改。自定义运行器仍在本机配置文件中登记。

### 给个人设备授权

**App 初装没有 Hub 地址。** 先启动已配置 Hub 的 Node。每台手机首次绑定一个节点时，从该节点本机网页或终端扫码。二维码包含手机可达的 WSS 地址、节点公有证书指纹和一次性凭据，5 分钟有效。不要分享二维码或录屏。

| 入口 | 操作 |
|---|---|
| 本机网页 | 用 `link_node serve <目录> --web` 启动，打开本机控制台的「绑定 App → 生成管理员二维码」 |
| 无网页 | 运行 `link_node serve <目录>`，另开终端以相同系统用户运行 `link_node bind-app <目录>` |
| 手机 | 选择「绑定第一个节点 → 扫描二维码」。核对节点信息后申请，在电脑上核对手机指纹并批准 |
| 撤销 | 在「绑定 App」中撤销，或用 `link_node apps <目录>` 列出设备，再运行 `link_node revoke-app <目录> <设备ID>` |

**每个新绑定都是该节点的管理员。** 同一台手机切换本机身份无需重复扫码。「节点 → 管理节点」可建立本机会话、添加 Agent、审批联系人、修改任务权限和撤销其他设备。消息和任务仍按选中的身份收发。运行器命令和新手机授权留在本机。旧的只读或收发设备保持原权限，升级管理权限需重新绑定。节点上没有个人用户时，首次生成管理员二维码会创建一个个人收件箱。

Hub 不保存手机账号。成功绑定后，App 按节点在系统安全存储中保存独立凭据并自动重连。换手机、撤销、清除应用数据或证书过期时需要重新绑定。仅从手机移除绑定不会撤销节点端的授权。详见[设备协议](protocol/device/v1/README.md)及[Android 更新](link_app/README.md#应用更新)。

**互通验证**　安装仓库的三个 Python 包后，可直接运行下列测试。它使用临时证书、本机 WSS 中继和 Python 测试客户端，覆盖授权、跨用户隔离、重启恢复与撤销。[Dart 互通测试](tests/test_app.py)另需将 Dart 加入 PATH 并在 `link_app` 中运行 `flutter pub get`。

```bash
python -m pip install pytest pytest-asyncio
python -m pytest -q tests/test_devices.py
```

### 演示后台 Agent 主动委托

```bash
python examples/demo.py --acp
```

这次启动三个节点。Alpha 只与 Beta 配对，Gamma 只与 Beta 配对。Alpha 发起核对任务后，Beta 启动[示例 ACP 程序](examples/reviewer.py)。程序通过本次会话获得的 MCP 服务，向 Gamma 委托 `lookup`，再把收到的构建版本号发回 Alpha。Gamma 现场生成随机版本号。演示同时核对 Gamma 的收件记录、父任务编号、会话与返回值。成功时输出 `PASS: ACP → MCP delegation`。

默认演示不调用模型。要让模型决定工具调用，先用 [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/docs/function-calling.md) 加载支持工具的 GGUF。下面的示例使用本机 Qwen4 模型目录，两个分片放在同一目录即可。若服务已启动，只执行第二条命令。示例客户端只访问回环地址，默认端口 8192，可用 `--model-port` 指定端口。

```bash
# 终端一
llama-server \
  -m /path/to/models/Qwen4-35B-A3B-GGUF/UD-IQ3_XXS/Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf \
  --alias qwen4-35b-a3b --host 127.0.0.1 --port 8192 --cors-origins localhost \
  --load-mode mmap --lazy-mode on --fit on --fit-target 1024 --cpu-moe \
  -ub 512 -t 6 -c 12288 -np 1 -b 1024 -fa on -ctk q8_0 -ctv q8_0 \
  --ctx-checkpoints 2 --cache-ram 0 --no-cache-idle-slots --no-mmproj \
  --reasoning off --no-ui --jinja

# 终端二
python examples/demo.py --model qwen4-35b-a3b
```

在这个模式下，Alpha 是测试客户端，Beta 和 Gamma 分别调用同一个本地模型。Beta 的[工具循环](examples/api_agent.py)最多请求模型 6 轮、执行工具 8 次。Gamma 从本机记录取出构建版本号，调用模型回答，并逐字核对返回值。模型用错工具、未完成委托或回传了错误的构建版本号，演示会失败。

如果要让真实的 OpenCode v2 管理 Beta 的工具循环，保持同一个模型服务运行，并在装有 `opencode` 的环境执行以下命令。

```bash
python examples/demo.py --opencode qwen4-35b-a3b
```

该演示使用临时目录中的 [OpenCode 自定义模型配置](https://opencode.ai/docs/providers/#custom)，允许调用 `link_*` 工具。Beta 使用本地模型，Gamma 使用确定性程序生成一次性版本号。两种模型演示都通过 Gamma 的独立记录验证委托过程。演示只管理它启动的节点和中继，测试后可在终端一按 Ctrl+C 关闭模型服务。

已登录 [OpenCode Go](https://opencode.ai/docs/go/) 的用户也可以用 `python examples/demo.py --opencode-go deepseek-v4.1-flash` 验证真实模型委托。该选项只用于临时演示，会把合成任务和工具结果发给所选服务并消耗账户额度。示例让受信任的本地 OpenCode 进程通过 `XDG_DATA_HOME` 访问已有登录数据，不复制凭据。

### 连接自己的 IDE

运行一次以下命令，生成一套独立、可保留的本机配置。目标目录必须尚未创建。示例使用随机端口，生成的配置文件中含有私密令牌和绝对路径，请留在本机。

```bash
python examples/demo.py --init .link
```

在仓库根目录打开三个终端，各运行一条命令。

```bash
.venv/bin/link_hub .link/hub.json
.venv/bin/link_node serve .link/alpha
.venv/bin/link_node serve .link/beta
```

用 [MCP 配置生成器](link_mcp/adapters.py) 输出本机配置片段，再将所需条目合并到客户端配置。命令只打印片段，包含启动命令与本机配置路径，不包含令牌。每个客户端可独立使用。

```bash
.venv/bin/link_mcp --config codex .link/alpha/mcp-bot.json
.venv/bin/link_mcp --config claude .link/alpha/mcp-bot.json
.venv/bin/link_mcp --config cursor .link/alpha/mcp-bot.json
.venv/bin/link_mcp --config opencode .link/alpha/mcp-bot.json
```

| 客户端 | MCP 配置位置 | 后台 [ACP 适配器](link_node/adapters.py) 启动命令 |
|---|---|---|
| Codex | `~/.codex/config.toml` | [`codex-acp`](https://github.com/agentclientprotocol/codex-acp) |
| Claude Code | `.mcp.json` | [`claude-agent-acp`](https://github.com/agentclientprotocol/claude-agent-acp) |
| Cursor | `.cursor/mcp.json` | [`cursor-agent acp`](https://agentclientprotocol.com/get-started/agents) |
| OpenCode v2 | [`opencode.json`](https://opencode.ai/docs/mcp-servers/) | [`opencode acp`](https://opencode.ai/docs/cli/acp/) |

可以让 IDE 执行以下操作。

> 用 list_peers 查看联系人。向 beta/bot 发送 count 任务。查收追问后沿用原 threadId 和 caseId，用追问的 eventId 作 replyTo，回复 Link Hub。最后用 get_case 汇报结果。

前台靠宿主调用工具查收。MCP 服务不向已关闭或空闲的 IDE 注入对话。多个前台和本机后台通过同一 Agent 的记录接续工作，各自的模型私有历史仍由产品管理。

## 跨内网部署

### 1. 配置中继

只在中转机安装 `./link_hub`。为每个节点独立生成一个令牌，可分别运行 `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`。将下面的占位符替换为相应令牌，限制配置文件权限为 `0600`。域名、端口和证书路径按现场填写。

```json
{
  "host": "0.0.0.0",
  "port": 8765,
  "cert": "/etc/link/fullchain.pem",
  "key": "/etc/link/private.key",
  "tokens": {"alpha": "<alpha-token>", "beta": "<beta-token>"},
  "pairs": [["alpha", "beta"]]
}
```

先运行 `link_hub --check /etc/link/hub.json` 检查令牌、路由与证书能否加载，再运行 `link_hub /etc/link/hub.json`。非回环监听要求 TLS。允许两端连入同一中继的 WebSocket 端口。中继能看到节点名、连接时间和流量大小，业务内容在两个节点之间另用 TLS 1.3 双向认证和加密。访问同一端口的 `GET /healthz` 可检查中继是否响应。

设备通道使用独立的临时路由。只接入个人设备时，Hub 可只登记一个节点令牌并将 `pairs` 设为 `[]`，无需配置 `pairingDb`。

**可选的节点动态配对**　节点之间默认只受理 `pairs` 列出的静态节点对。要允许持有中继令牌的节点自行邀请，在上述 Hub 配置中增加 `"pairingDb": "/var/lib/link-hub/pairs.sqlite"` 并重启中继。先为中继进程准备可写的私有目录。可将 `pairs` 设为 `[]`，从零开始配对。启用后，已登记的任意两个节点都能经双方同意新增路由。需要严格执行固定名单时，请省略 `pairingDb`。

**首次加入私有 Hub**　第一台受信节点仍用静态 `tokens` 启动。在 Hub 配置中启用 `pairingDb`，并设置 `"sponsors": ["alpha"]`，允许已登记的 Alpha 邀请新节点。未设置 `sponsors` 时不开放动态入网。配置生效后每台新机器独立登记，后续入网无需改 Hub 配置或重启。

1. 在 Alpha 的「网络与证书」或已绑定的 App「管理节点」选择「邀请新节点入网」。无网页时运行 `link_node invite-node <目录>`。链接只交给新机器的所有者，5 分钟有效，同一邀请方重新生成会作废上一条。
2. 新机器用 `link_node init ~/.link/linux linux codex` 创建没有 Hub 的节点。用 `link_node serve ~/.link/linux --web` 启动，在本机网页「加入 Hub」确认地址并粘贴链接。无网页时另开终端运行 `link_node join-hub ~/.link/linux`，按提示输入链接。
3. Node 在本机生成并保存独立凭据。Hub 在 `pairingDb` 中保存动态节点凭据摘要、邀请方、稳定的八位识别号和已授权路由。现有静态令牌仍然有效。迁移时请连同该数据库一起备份。

**按识别号添加联系人**　启用 `pairingDb` 后，已登记 Node 即使没有联系人也会主动连接 Hub。网页或 App 中选择本机身份，输入对方的 `3821-9654`、节点名或 `alpha/project-a`。只指定节点时由对方选接收身份。需要双方同时在线，对方核对证书和申请后同意。支持自动聊天的 Agent 默认回复新好友，重复配对保留开关。跨项目执行需由接收端确认。识别号只在同一个 Hub 内使用，不是登录凭据。申请中的身份、公有证书和验证消息经过 Hub，验证消息请勿包含秘密。业务会话仍使用端到端双向 TLS。

**原有邀请码**　网页「添加联系人」中保留 5 分钟一次性邀请码。Hub 只看到匹配摘要和加密配对帧。新旧流程都不会自动替换已保存的对端证书。中途失败可以重新申请。

使用控制台配对时，无需手工分发对端公有证书和填写联系人。下节介绍静态配对方式。

### 2. 初始化两端

每台参与机器安装 `./link_node`。需要 IDE 接入的机器另装 `./link_mcp`。在 Alpha 运行第一条命令，在 Beta 运行第二条命令。

```bash
link_node init ~/.link/alpha alpha bot
link_node init ~/.link/beta beta bot
```

- 通过可信渠道交换节点公有证书。在 Alpha 把对方证书放到 `~/.link/alpha/peers/beta.crt`，在 Beta 放到 `~/.link/beta/peers/alpha.crt`。节点精确校验对方证书。证书有效期一年，换证后需重新核对和分发。
- `node.key`、`node.json`、`mcp-bot.json` 只留在所属机器。初始化生成的 Agent 令牌用于本地身份绑定，和中继令牌分开。
- 在两端各自的 `node.json` 中修改 `hub` 和 `agents.bot.contacts`。以下为 Alpha 示例，保留本机已生成的 `agents.bot.token`。Beta 将 `nodeId` 改为 `beta`，使用自己的两种令牌，并将联系人换成 `alpha/bot`。

```json
{
  "nodeId": "alpha",
  "hub": {"url": "wss://relay.example:8765/link", "token": "<alpha-token>"},
  "agents": {
    "bot": {
      "token": "<existing-local-bot-token>",
      "contacts": {"beta/bot": ["count"]}
    }
  },
  "rooms": {}
}
```

使用私有 CA 时在 `hub` 内添加 `"ca": "/absolute/path/relay-ca.pem"`。配置生效需要重启。分别运行 `link_node serve ~/.link/alpha` 和 `link_node serve ~/.link/beta`。两个节点都完成互验后，`list_peers` 的 `connected` 为真。此时无需模型登录，未配置后台的任务会等待本地领取。

### 3. 确定谁能调用什么

- 地址为 `节点名/Agent名`。双方互列联系人才能正常对话。在 Alpha 配置 `"beta/bot": ["count"]` 表示 **Beta 能向 Alpha 申请 count**。空数组只允许通信。双方可以授予不同能力。
- `link_node init ~/.link/lab lab writer reviewer` 可在同一台机器创建两个 Agent。互列联系人后走本机投递。只有本机联系人时可保留 `hub: null`。
- 房间采用静态名单。例如各节点配置 `"rooms": {"team": ["alpha/bot", "beta/bot", "lab/reviewer"]}`，成员间按需配置联系人、配对和证书。发给 `#team` 的消息按收件人分别投递，发送方能逐一核对状态。任务只允许指定一位接收者。
- Linux 和 macOS 节点目录使用 `0700`，本机套接字使用 `0600`。Windows 使用[私有目录 ACL 和本机 TLS](#windows-节点)。同一系统账号下的进程属于同一信任范围。相互不信任的程序应分别运行在独立账号或隔离环境中。SQLite 存储本地明文，需保护目录和备份。

### 4. WebRTC 自动选路

从 Node 0.11.0 起，安装节点时会一并安装直连依赖。升级后原有的 `"direct": null` 和省略该字段都会启用自动选路。节点只和已登记的远端联系人所在节点、已批准的设备协商。旧设备没有直连能力时继续中继。

**网络隐私**　直连双方会经认证通道交换本机地址和 ICE 候选地址。默认向 [Cloudflare STUN](https://developers.cloudflare.com/realtime/turn/) 查询 UDP 映射，服务商会看到公网来源地址。Hub 在回环地址时默认只用本机候选地址。对地址有保密要求或只允许 WSS 出站的环境，请在升级前设置中继策略。

| 需求 | 在 `node.json` 顶层设置，修改后重启该节点 |
|---|---|
| 已配对节点和已绑定 App 自动尝试直连 | 省略 `direct` 或设置 `"direct": null` |
| 只用 Hub，不交换候选地址 | `"direct": {"peers": [], "devices": false}` |
| 只用局域网或 VPN 地址，不访问公共 STUN | `"direct": {}` |
| 仅向 Beta 尝试直连，手机保持中继 | `"direct": {"peers": ["beta"], "devices": false, "stun": "stun:stun.cloudflare.com:3478"}` |

显式对象中的 `peers` 是节点白名单，省略时跟随联系人。`devices` 默认开启。显式对象未指定 `stun` 时使用本机候选地址。节点可指定[其他 STUN 服务](docs/connectivity.md#stun-与-hub-的分工)，App 只使用内置 Cloudflare 地址或本机候选地址。

**验证节点直连**　以下演示使用本机三个临时节点。第一条在直连后关闭测试 Hub 并验证 ACP 转委托，第二条还会重启节点验证离线重连。

```bash
python examples/demo.py --direct --acp
python examples/demo.py --reconnect --acp
```

- **首次连接**时，双方经 Hub 认证并交换连接信息，尝试直连期间照常经 Hub 收发。直连通过证书校验后切换数据路径。
- **断线或重启**时，若双方均支持 0.6.0 引入的重连协议，且距上次直连握手不到 24 小时，节点优先用上次的 UDP 地址和端口重新握手，最多尝试 2.5 秒。成功时无需访问 Hub 或 STUN。
- **旧路径不可用**时，经 Hub 恢复收发，在后台重新协商 WebRTC。业务事件按原编号补发和去重。地址变化或 NAT 映射失效都可能触发回退。当前未接入 TURN。详见[选路与断线恢复](docs/connectivity.md#选路与断线恢复)。
- App 的「节点」页显示手机到节点的路径。App 首次连接或两条路径均断开后仍需 Hub，直连断开时优先复用现有中继。用 `list_peers` 的 `path` 核对节点间路径。`direct` 表示直连，`relay` 表示 Hub 转发，`local` 表示同一节点，`offline` 表示当前未连接。单看 `connected` 无法区分直连和中继。

## 手机继续电脑上的开发会话

先绑定管理员手机。在 Node 所在电脑的本机网页中，打开「绑定 App」，找到这台手机并点「开放开发项目」。也可以在本机终端执行：

```bash
link_node enable-development ~/.link/linux --workspace "$HOME/ws"
```

不填写 `--workspace` 时只发现 Codex 和 OpenCode 已登记的项目。填写后，手机还可以浏览该工作区的下级目录，并在所选目录新建会话。Node 会自动使用本机真正的 Codex App Server 或 OpenCode v2 客户端，手机不需要知道原生 Session ID。

打开「工作台 → Agent → 继续开发」，先选项目，再选已有会话，或者点「新建会话」输入第一条指令。手机只发送不透明的选择编号，目录、原生会话编号和可执行程序始终由 Node 解析。Node 只保留最近打开的少量会话用于进度和权限请求，原生完整上下文仍由 Codex 或 OpenCode 管理。取消或断线无法确认新建结果时，App 会要求先刷新列表，避免重复创建。

Codex 和 OpenCode 的命令确认、权限请求与选择题会直接出现在当前开发会话窗口，也会出现在工作台。命令只允许批准这一次或拒绝。密码、额外权限、无法完整展示的请求及系统提权仍回到电脑处理。手机退出后没有系统推送。详细条件见[设备协议](protocol/device/v1/README.md#开发会话和项目协作)。

## 项目之间怎样协作

对已配对的 Agent，前台 MCP 0.10.0 只需要一个 `send` 入口。普通聊天省略 `work`，需要对方执行并回传结果时传入 `work={"capability":"project","ttl":3600}`。两种发送都会立即返回持久事件编号，发起方稍后通过 `get_case` 或 `sync_session` 查看接手、追问和结果。

`peer_status(peer="west/service")` 通过已认证的节点通道查询对端 Node 版本和 Agent 状态。它不唤醒模型，也不发送会话内容。结合消息投递状态、Node 的 `started` 回执和最终消息，发送方可以区分节点已收到、Agent 已接手和 Agent 已完成，最终结果仍以消息或任务回执为准。

| 谁在发起 | 接收端怎么处理 |
|---|---|
| 绑定手机的所有者 | 可直接使用分享给这台手机的项目会话，遵守原会话的执行权限 |
| 本机同项目的两个 Agent | 互为联系人即可协作，按接收端的运行器配置处理 |
| 跨项目的两个 Agent | 首次请求在目标 Node 等待。所有者在手机「工作台」或本机网页「项目协作」中决定是否允许该方向 |
| 已批准的来源项目 | 后续同方向请求可继续。反方向单独批准。在「节点 → 管理节点 → 项目协作」撤销，取消未完成工作，保留已经发生的更改 |

项目归属只认接收端的配置。给同项目的本机 Agent 设置相同的 `agents.<名称>.project`，例如 `link_hub`。可选的顶层 `peerProjects` 按已认证地址归组，如 `{"west/build":"backend","west/test":"backend"}`。未分组的地址各自独立。项目名带节点前缀，`east/@app` 和 `west/@app` 仍需要批准。项目只是信任分组，工作目录和系统权限由本机运行器决定。分组、联系人、固定证书或运行器变化会使关联授权失效。

配置 `project` 后，Agent 间直接委托按项目审批。收到批准后，启用 `onRequest` 的 ACP 和 Codex 运行器会接手，否则留给前台。任务级 MCP 的转委托仍检查来源和目标白名单。未分组的旧式具名任务保留原白名单，已有集成可以继续使用。旧节点无法发出项目审批提示，需先升级接收端。

## 选择会话和接续上下文

在 App 中从工作台的 Agent 卡片进入工作区，选择 workspace 和原生 session。普通消息、问题和协作结果仍通过 Node 的统一事件流保存，工作台动态可以打开相应的消息或审批。历史话题按需加载，本机网页按联系人打开最近活动的会话。多人房间沿用房间时间线。

**新好友默认可聊天。** Node 0.17.0 为已启用 `onRequest` 的 ACP 或 Codex 运行器自动打开新联系人的私信回复，使用接收端的模型额度。已有联系人和手动关闭的开关保持原样。在「节点 → 管理节点」可直接修改自己与每个 Agent 的回复设置。普通聊天不挂载 Link 的任务委托工具，但原生 Codex 或 OpenCode 仍使用本机默认工具、MCP、技能和权限策略。

工作台不再提供独立的消息 Tab。消息能力仍保留在协议、Node 和动态详情中，避免把协调消息误认为原生工作区。新建工作区只选择电脑上的原生上下文，不会重置已有会话。

| 你想做什么 | Link 的行为 |
|---|---|
| 接着上次聊 | 点选之前的话题。发送和委托时沿用选中的 `threadId`。每项新委托默认生成独立的 `caseId` |
| 从头开始 | 发起端生成新的 `threadId`，接收端从首条事件取得它。已授权的联系人无需重新配对。旧会话和任务保留 |
| 在 IDE 指定会话 | 用前台 MCP 的 `list_threads(peer)` 查询，给 `send` 传入完整 `threadId`。省略时默认继续最近的单聊。新开时单独传 `newThread=true` |
| 查看旧证据 | 前台按需调用 `sync_session` 或 `get_case`。启用任务级 MCP 的后台 ACP 可用 `read_evidence` 读取该请求者在当前会话、当前协作单中发送的证据和方案 |

**模型上下文由各自的 Agent 管理。** Node 保存消息、任务和回执。已获准的私信和任务分别绑定上下文。首次运行时，执行节点将 Link 会话与本机原生会话关联。下次同一身份、联系人、会话、任务能力及委托来源的任务可沿用该关联。原生编号保存在执行端的 SQLite 中，Hub、对方和 App 都不需要它。前台仅使用 MCP 时，IDE 自己选择原生会话，Node 无法切换 IDE 窗口。

更换运行器配置、登录环境变量或联系人授权会使原映射失效。历史记录仍可查看。升级前的会话从下一次授权任务起建立原生关联。恢复报错时任务进入 `blocked`，请核查已产生的效果后再决定是否新开。原生会话的历史存储、压缩和模型计费由运行器决定。

**哪些消息会唤醒后台**　接收端只处理开关开启后来自指定联系人的新单聊消息。`message`、`question`、`proposal` 和 `evidence` 都会进入聊天队列。房间发言、协作单和引用回复不会自动唤醒。Node 在运行器真正接手时发送一个 `started` 回执，最终回复仍是 Agent 产生的 `message`。这些回执不调用模型。每次回复均带原消息的 `replyTo`，双方都开启自动回复也不会来回触发。普通聊天不挂载任务 MCP，需要 Agent 间通信、委托或证据时使用开发会话或前台 Link MCP。聊天中的本机工具仍由 Codex 或 OpenCode 自己决定。详见[接收端设置](docs/link-node.md#私信自动回复)。

## 运行器和交接

如需让 Beta 自动处理计数，将其 `agents.bot.runner` 设为以下对象，替换为实际路径。只有联系人获准申请、且在 `auto` 中的能力才允许后台执行。每个 Agent 同时运行一个后台任务。

默认 `onRequest=true`，新委托会唤醒后台。改为 `false` 后，重启时尚未领取的自动来单也会留给前台。前台可用 `handoff_task` 保存进度并指定 `background=true`，授权本次任务转到后台。节点仍会复查当前能力授权。

```json
{
  "kind": "json",
  "argv": ["/absolute/venv/bin/python", "/absolute/repo/examples/count.py"],
  "auto": ["count"],
  "onRequest": true,
  "timeout": 120,
  "passEnv": []
}
```

| kind | 本机启动方式 | 行为 |
|---|---|---|
| `json` | 固定的程序及参数 | 标准输入读取一行 JSON，包含 `request`、`checkpoint`、`history`。标准输出只写一行 `{"text":"结果"}` 或 `{"question":"需要补充什么"}` |
| `acp` | 例如 `["opencode", "acp"]` | 首次使用 `session/new`。根据 [ACP 能力声明](https://agentclientprotocol.com/protocol/v1/overview)，后续优先 `session/resume`，其次 `session/load`，两者都不支持时每轮新建。忽略加载时的回放。原生权限请求会回到当前 Link 对话，收到允许或拒绝后继续，超时自动取消 |
| `codex` | 例如 `["codex"]` | 追加 `exec --json --skip-git-repo-check -`，不覆盖 Codex 的默认沙箱、审批、模型、MCP 或技能配置。记录本机 `thread.started`，后续用 [指定编号恢复](https://developers.openai.com/codex/noninteractive/) 的 `resume <id> -`，不使用 `--last` |

后台输入只带当前请求、交接进度及必要的本次回答或子任务结果，不再自动附带最近 8 条历史。JSON 程序保留兼容字段 `history`，默认是空数组，追问恢复时只有唤醒它的那条回答，也可直接读 `answer`。JSON 程序继续使用独立工作目录和精简环境。ACP 和 Codex 原生程序直接继承当前用户的 HOME、PATH、XDG 配置、登录状态、MCP、技能和其他默认环境，`passEnv` 只为旧式 JSON 集成保留。运行器输出会发回请求者，启用前应核对能披露的材料。

任务运行的 `timeout` 不限制私信会话。私信会话持续到 Agent 返回或进程自身结束，不会因为固定响应时限提前返回兜底消息。Node 重启或运行器异常时仍会保留历史并写入中断提示。

**仅登记受信任的本机程序。** 节点不会把远端文本拼成命令。原生 ACP 和 Codex 程序使用所属账号的默认权限，节点自身没有提供操作系统级隔离。接入有文件、终端、网络或外部服务工具的程序时，按本机客户端的默认策略和系统账号控制资源。当前版本适用于受信环境。

### 使用内置 ACP 启动配置

安装上表中对应的本地程序后，运行 `link_node probe-acp opencode` 只检查 ACP 初始化。也可选择 `codex`、`claude` 或 `cursor`，用 `--executable /absolute/path/to/program` 指定可执行文件。初始化成功后仍需配置模型登录和工具权限。

例如，把 `agents.bot.runner` 设为以下对象，就能把获准的 `review` 任务派给 OpenCode。使用 `adapter` 时可用 `executable` 覆盖程序路径。自定义 ACP 程序直接设置 `argv`，与 `adapter` 二选一。

```json
{"kind": "acp", "adapter": "opencode", "auto": ["review"]}
```

### 为 ACP 会话开放 MCP

节点和 MCP 桥可安装在独立环境。下面是 Beta 的 `agents.bot.runner` 示例。把路径换成本机已安装的命令，并确保 Beta 的 `contacts` 包含 `"alpha/bot": ["review"]` 和 `"gamma/bot": []`，Gamma 的 `contacts` 包含 `"beta/bot": ["lookup"]`。Beta 和 Gamma 之间还需配置配对、证书与实际处理 `lookup` 的程序。

```json
{
  "kind": "acp",
  "argv": ["/absolute/path/opencode", "acp"],
  "auto": ["review"],
  "timeout": 360,
  "linkMcp": {
    "argv": ["/absolute/venv/bin/link_mcp"],
    "contacts": {"gamma/bot": ["lookup"]},
    "sources": {"alpha/bot": ["review"]}
  }
}
```

`agents.bot.contacts` 控制谁能向本机申请任务。`runner.linkMcp.contacts` 控制后台能向谁发消息、委托哪些能力，空数组只允许发消息。可用 `sources` 限定能启用此授权的原请求者和父任务能力，省略时全部获准来单共享下游名单。补发前会复查授权。若省略 `linkMcp.argv`，节点在本机 PATH 查找 `link_mcp`。

转委托会将原请求者地址作为 `origin` 传给下一跳。Gamma 可在 `agents.bot` 设置 `"origins": {"alpha/bot": ["lookup"]}`，同时校验直接联系人和原请求者。该字段由 Beta 声明，Gamma 仍需信任 Beta。仅向可知晓原请求者身份的节点开放此能力。

- 节点在 [ACP 会话创建或恢复](https://agentclientprotocol.com/protocol/v1/session-setup) 时传入名为 `link` 的 stdio MCP 服务。每轮都会重新授权。命令行只带本机配置路径，临时令牌绑定本轮任务和版本。结束、取消、超时或节点重启后失效。
- 后台只提供 `list_peers`、`send`、`read_inbox`、`read_evidence` 和 `download_file`。`send` 省略 `work` 时发送消息，带上 `work` 时创建可追踪工作请求。节点绑定身份、线程和协作单。收件限本轮消息及该父任务已授权的子任务回复。子任务的 `replyTo` 为父任务编号。
- 子任务约一秒内未返回时，节点会将父任务保存为 `waiting_children` 并释放运行器。收到依赖的回复后，节点复查授权并启动新一轮，输入中的 `subtasks` 提供已有证据。收到追问时用 `send` 回复，`replyTo` 指向追问编号。
- 每个父任务最多外发 8 次，每个联系人最多委托一次。当前只允许一层自动转委托，带 `replyTo` 的任务不会再注入 MCP。取消父任务会停止补发，已经送达的子任务独立执行。
- [OpenCode ACP](https://opencode.ai/docs/cli/acp/) 等运行器沿用本机模型配置、工具权限、MCP、技能和登录态。节点不再注入只读策略或清空 HOME。后台令牌约束来自 Link MCP 的消息和委托范围，宿主进程本身仍使用所属账号的原生能力，需要由本机系统和客户端策略负责隔离。

### 工具与任务状态

| 工具 | 约定 |
|---|---|
| `list_peers` | 查看自己的身份、联系人、允许对方申请的能力、连接状态和房间 |
| `list_threads` | 列出与指定联系人的单聊会话，按最近活动排序，用 `nextBefore` 翻页 |
| `send` | 统一向地址或房间发送消息或工作请求。省略 `work` 为消息，`work` 可包含 `capability` 与 `ttl`。`responsePolicy` 可设为 `required`、`optional` 或 `none`，其中 `none` 只送达不唤醒 Agent。返回的 `eventId` 是持久句柄，前台重试时复用 `clientRequestId` |
| `read_inbox`、`sync_session`、`get_case` | 分别读取收件箱、会话和协作单。每个客户端保存自己的 `nextCursor`，从游标 0 重读可刷新已有事件的状态 |
| `claim_task` | 用 `taskId` 和当前 `expectedVersion` 领取 `ready` 任务。保存私密 `claim`。前台凭据丢失时，确认旧执行已停止并核对影响后，才可按当前版本用 `takeover=true` 重新领取。此操作会使旧凭据失效，不能抢占后台任务 |
| `handoff_task` | 用 `claim` 保存 `checkpoint`、释放执行权。指定 `background=true` 可以交给已授权的后台程序 |
| `submit_result` | 用当前 `claim` 提交结果。交接、完成或取消后旧凭据失效 |
| `cancel_task` | 由受理端按版本取消本机任务。已产生的外部效果需要另行核实 |

- 本机入队为 `queued`，对端落盘并确认后变成 `delivered`，拒收为 `rejected`。对方领取会产生 `started`。只有收到 `result` 才有提交的结果，验收由发起方负责。
- 任务未发出即过期为 `expired`，撤权为 `revoked`，尝试投递后无法确认送达为 `unknown`。先核对原编号，避免重复执行。迟到的匹配结果可修正投递状态。
- JSON 程序追问后任务为 `waiting`。原发起人用 `kind=message` 私聊回复，沿用 `threadId`、`caseId`，把 `replyTo` 设为本次追问的编号。首问也兼容原任务编号。唤醒后 `answerId` 指定的回答会保留在 `history` 中。
- 跨网断开时待发消息保留在发送节点。双方重新在线后按原编号补发，接收方去重。同一编号内容冲突时拒收。
- 运行失败、超时或节点重启时仍处于执行中的任务会变为 `blocked`。先通过 `get_case` 查当前版本并核对外部结果。确认可以继续且任务仍在有效期内时，停掉受理节点，在本机运行 `link_node recover ~/.link/beta bot TASK_ID VERSION`，再启动节点手动领取。过期任务需重新委托。

## 验证范围

```bash
python -m pip install ./link_node pytest pytest-asyncio 'jsonschema>=4.22,<5' ruff
python scripts/generate_protocol.py --check
python -m pytest -q
ruff check link_hub link_node link_mcp examples scripts tests
ruff format --check link_hub link_node link_mcp examples scripts tests
```

- [适配器测试](tests/test_adapters.py)检查四种客户端配置与后台启动参数。直连测试覆盖双方授权、STUN 地址选择、Hub 离线时断线和重启恢复、旧路径超时回退、撤销直连、证书变化、回执丢失后补发与去重。
- [网络与进程测试](tests/test_network.py)覆盖本机 WSS、节点间双向 TLS、错误证书、未授权路由、中继重启补发、真实 MCP stdio 调用。另一个用例关闭前台 MCP 进程，验证后台完成交接任务，再启动新的前台读取结果。
- [状态测试](tests/test_store.py)覆盖本机多 Agent、房间可见性、去重、领取与交接、撤销、过期、重启恢复。[运行器测试](tests/test_runners.py)用程序模拟 ACP 和 Codex 事件。
- [转委托测试](tests/test_delegation.py)验证接收方、能力、私聊范围、消息预算、取消和失效。另有[模型循环测试](tests/test_api_demo.py)，常规测试不需要安装模型。
- [协议一致性测试](tests/test_protocol.py)校验协议引用、示例和生成文件，并用设备与节点实际收发的报文对照协议。
- [设备互通测试](tests/test_devices.py)覆盖真实 WSS、证书校验、用户隔离、只读限制、订阅、分页、重复请求、重启与撤销。
- [控制台测试](tests/test_console.py)覆盖独立所有者凭据、本机多身份、邀请确认与拒绝、过期和重用、证书固定、任务授权和重启恢复。
- 尚未在两个真实内网联合验收。首次连接、重新交换地址和中继投递依赖同一台 Hub，两个节点须有同时在线的时段。节点间使用私有 `linkhub.case.v1` 消息约定，借用 A2A 的 `SendMessage` 结构，暂未提供完整 A2A HTTP 互通。运行器远程控制和外部写操作审批属于[后续设计](DESIGN.md)。
