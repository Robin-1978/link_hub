# Link · Android 设备客户端

<p><img src="../docs/assets/link-mark.svg" alt="Link App" width="96"></p>

[节点授权](../README.md#给个人设备授权) · [设备协议](../protocol/device/v1/README.md) · [用户与设备](../DESIGN.md#2-用户怎样从手机和电脑接入)

**首次打开时没有默认 Hub，也不会探测局域网。** Android 10 及以上设备通过 Node 的绑定二维码取得连接地址。手机绑定的是物理 Node，App 只显示 Codex、OpenCode 等 Agent。内部管理主体不会作为用户、联系人或 Agent 出现在界面中。每台手机与每个节点只需绑定一次。当前 Node 0.32.3 和 App 0.0.89 使用统一的 `Work` 事件模型，节点版本会显示在「节点」页的 Node 卡片中。完整 Node 管理绑定需要 Node 0.24.7，按识别号申请联系人需要 Hub 0.4.0 启用 `pairingDb`。同一手机可独立连接不同的 Hub。App 默认保持简体中文，也可以在「节点」页切换 English 或跟随系统。Agent 生成的内容保持原文。

Agent 通过 MCP 的 `send` 发给已授权的个人地址，如 `east/robin`。省略 `work` 是普通消息，带上 `work` 就是可追踪工作请求。手机点开回复后，Agent 可在 `read_inbox` 里用 `replyTo` 和 `threadId` 对照原问题。手机离线时由 Node 保存消息，重新连接后同步近期记录，更早的内容可从会话中加载。

App 与 Node 的安全连接使用 Link Device Protocol。App 直接消费 Node 返回的 `work` 投影，使用同一套 Message、Task、Artifact 和状态语义显示普通消息、协作记录、进度和附件。手机不直接暴露为公网 A2A Endpoint，设备绑定、证书、缓存、撤销和 Node 管理仍由 Link 设备协议负责。

**电脑还没安装？**　在欢迎页或绑定页点「电脑还没安装？」复制安装说明，交给电脑上的 Codex 或 OpenCode。说明只含公开指南和检查步骤。入网链接、令牌和绑定二维码留在本机。

**从工作台开始**　电脑按节点分组。置顶优先，其他在线节点按待确认、运行中、未读和最近操作排序。节点名旁显示连接路径。同步延迟时保留连接并自动重试，断线后单独显示重连状态。点 Agent 卡片选择工作区和会话，点右侧三角直接继续卡片上的项目与会话。另有会话运行时，点运行提示进入对应会话。Agent 之间的内部协作留在 Node，不占卡片、不影响排序。需要你批准的跨项目协作仍在工作台上方显示。工作区为空时，在对应电脑的 Node 网页选择「绑定 App → 设置工作区」。收件箱提供动态、全部记录和附件筛选。

**开发会话显示和模型**　打开的会话会在 Codex 产生文本、计划或命令输出时自动刷新，不需要反复下拉。消息按用户、Agent、工具和进度分色显示，代码块使用等宽深色区域。点会话顶部的设置按钮才读取当前客户端的可用模型，不点则沿用原生会话当前模型。选中的模型只附着到下一条空闲指令，OpenCode 的变体和 Codex 的推理强度会作为该模型的选项展示。当前运行中的一轮不会被手机切换。丢失一次通知时，页面会静默恢复读取且不会闪动或清除已经显示的消息。附件上传会在回形针位置显示进度，当前会话的兜底读取只请求这一个会话。通用 ACP 从首轮开始即可查看进度、确认一次性权限和停止本轮。模型和强度仅在有多个选项时显示。客户端不支持运行中插入时，输入保留在草稿里，需要等本轮结束再发送。命令输出折叠为单行预览，需要时再展开完整内容。手动刷新只读取当前打开的会话，默认恢复读取间隔为 15 至 30 秒。Codex 忙时，手机发送会用 `turn/steer` 加入当前回合，在下一个工具或结果边界处理。没有活动回合编号时才回退到 Codex 的持久 `thread/queue/add` 队列。OpenCode 在运行中使用 `delivery: "steer"`，空闲时使用 `delivery: "queue"`。IDE 与手机因此共享原生输入语义。

**等待队列与恢复**　输入框上方用一行区分「插入」和「排队」。插入属于当前回合，优先显示最近一条原文。普通队列显示最近一条，点开可查看最多 8 条预览。跳过只启动普通队列首条。确认时队列已空就保留当前运行，Link 不会重发插入指令。手机不保存这两个队列。OpenCode 从原生收件箱读取，Codex 的插入提示仅覆盖当前 Node 连接提交且已确认、尚未出现在会话中的输入。其他终端的私有 Steer 等待列表无法直接读取。断网后送达不明确的内容单独列在「待核对」中，先检查原会话，再复制原文或仅清除这条手机提示。App 不会自动重发。

普通刷新保留旧历史。若本页异常，可在工作页的会话设置中选择「重新同步本会话」。收到有效的非空记录后只重建当前页面，较早的本地记录可能减少。保留电脑上的原始会话、草稿、待核对指令、附件和其他会话。无需清除整个应用数据。

**待处理**　跨项目协作由目标节点的所有者按方向批准一次，之后可在节点管理中撤销。电脑原生会话发来的命令确认只批准本次操作。打开工作台还可以回答选择题和文字问题。已在电脑解决的请求会移出列表。「全部已读」只清未读数。追问保留到答复或明确忽略。点开对方主动发来的私信，首条回复关联原消息，方便发起端用 wait_reply 接收。

**同一个联系人可以有多个会话。** 每位联系人只占一行，显示草稿或最后一条消息。点联系人会优先回到草稿，没有草稿时接着最近的会话聊。点联系人下方的「3 个会话」或「历史会话」可以查找旧会话。在聊天页点顶部话题也能切换。点「新会话」从头开始，首次发送后才创建记录。独立会话需要 Node 0.10.0 或更新版本。更早版本和多人房间沿用合并时间线。

**断线时可以写草稿。** 切换会话或返回列表会在内存里按节点、发件身份、联系人和话题分别保留草稿。重连后需要手动点「发送」。退出应用进程或清除缓存会丢弃未发送的草稿。只读设备只能查看历史。

**私信自动回复**　Node 0.24.3 上已启用后台聊天的 Agent 默认回复新好友。原有联系人设置保持不变。在「节点 → 管理节点」按 Agent 切换，只有收到的新消息才会唤醒模型并使用额度。

**后台工作通知**　在「节点」页开启并允许系统通知。App 通过原有设备连接接收提醒，通知只显示事项类型，点击可回到原生会话、个人对话或工作台审批。Agent 之间的内部回执不会触发手机通知。需要保持 Android 消息服务及网络可用，系统强制停用、清理进程或断网期间请重新打开 App 同步。App 进程保持运行时，重连后根据上一次同步的内容补提示待确认事项和可识别的新结果。冷启动不补发历史通知。无需云端推送账户。

**工作结果**　点最终回复的书本图标全屏阅读，或从会话设置选择「阅读最近结果」。新回复不会切换当前阅读的内容，复制和朗读跟随选中的结果。原生会话的结果留在对应会话。Agent 直接发给你的问题、结果和附件可在 Link 收件箱中查找。从个人对话打开协作记录，可查看参与方和各步骤状态。点击某一步筛选记录。「已返回结果」表示收到报告，「执行方已验证」附带执行方提供的依据，重要操作仍需核实。

**自动直连**　App 0.0.89 与 Node 0.32.3 在已绑定设备的加密通道中协商 WebRTC，重新核验证书后切换。节点页显示「P2P 直连」或「Hub 中继」。打洞失败时继续使用中继。已建立的直连可在 Hub 离线时继续使用，重新启动 App 需要 Hub。无需重新扫码。直连双方会交换网络地址，默认的 Cloudflare STUN 会看到公网来源地址。要关闭手机直连，在所属节点设置 [`direct.devices`](../README.md#4-webrtc-自动选路) 为 `false` 并重启节点。

**语音听写**　开发页面输入框为空时显示附件和麦克风按钮。按住麦克风开始使用 Android 系统语音识别，松开后把识别文字放回输入框，用户确认后再发送。录音不会上传到 Link Hub，识别服务是否联网由手机系统语音引擎决定。

**缓存升级**　0.0.58 及更新版本首次启动会清除不含 `Work` 投影的旧消息缓存，保留设备绑定和节点凭据，然后从 Node 重新同步时间线。原生 Agent 会话和 Node 历史不会被删除。

## 第一次连接

1. 给节点配置手机能访问的 WSS 中继地址。手机需要信任中继的 TLS 证书。电脑上的 `127.0.0.1` 从手机访问时指向手机自身。
2. 在 Node 所在机器的本机网页打开「绑定 App → 生成 Node 绑定二维码」。不启动网页时，在另一个终端运行 `link_node bind-app <目录>`。若二维码折行，请加宽终端。
3. 手机点击「绑定第一个节点」，扫描网页或终端的二维码。核对中继、用户地址和节点指纹，再申请绑定。
4. 在电脑上核对手机显示的完整设备证书指纹，然后批准。绑定窗口为 5 分钟。结果丢失时先检查电脑是否已批准，再从手机「节点」页使用原凭据重新连接。
5. 在「节点 → 管理节点」按 Agent 管理联系人和项目协作。首次接入原生客户端需要在电脑本机确认。手机工作台可继续已有会话，或从卡片进入项目新建会话。

| 页面 | 可用操作 |
|---|---|
| 工作台 | 处理确认请求、继续最近工作、打开 Link 收件箱 |
| 节点 | 查看版本和连接状态、管理 Agent 与项目授权、展开详情核对证书或移除本机绑定 |

新绑定统一使用节点管理员二维码，获得该 Node 的管理权限并在 Node 内切换身份。旧版产生的身份级绑定会在 App 中归并到同一个 Node，仍保留原凭据直到用户移除。手机不能自行批准另一台手机，不能更换运行命令。删除手机凭据后还需要在节点端撤销。后台提醒依赖设备连接，未接入厂商云推送。

## 应用更新

App 直接向 `api.github.com` 查询[公开的正式版本](https://github.com/Robin-1978/link_hub/releases)，从 GitHub 下载 APK。查询和下载都不经过 Hub 或 Node，也不发送节点信息或设备凭据。即使尚未绑定或 Hub 离线，也能在右上角手动检查。已有获批绑定时，App 启动会自动检查，发现更新后显示红点。手机无法访问 GitHub 时仍可使用原版本。没有内置更新功能的旧版需要先手动覆盖安装一次同签名的新版。

**自动验证**　涉及 App、Node、Hub、协议或打包脚本的推送和拉取请求会触发 [Android ARM64 工作流](../.github/workflows/android.yml)，也可在 Actions 页面手动运行。GitHub 托管环境检查协议、执行 Flutter 分析和测试、运行 Dart 与 Hub、Node 的互通测试，最后用一次性测试证书编译并验签 ARM64 包。工作流仅有仓库读取权限，结束时删除临时签名材料，不上传安装包。发布私钥只保存在本机构建机。

**发布到手机**

1. 更新 `link_app/pubspec.yaml` 中的版本号，并递增加号后的构建号。首次发布的 `0.0.1+5` 对应标签 `link-app-v0.0.1` 和 ARM64 版本码 `2005`。提交并推送，等待 Android ARM64 工作流通过。
2. 在[签名环境](#内测签名与模拟器验收)登录 GitHub CLI，从仓库根目录运行 `scripts/package-android.sh`。用 GitHub Releases 上传本次签名验签通过的 ARM64 包，保留 `link-app-<versionCode>-arm64-v8a.apk` 文件名和 `link-app-v` 标签前缀。
3. 在 GitHub 核对目标提交、文件名和摘要后点 **Publish release**。仓库公开，发布后任何人都能下载。客户端从最近 50 条记录中排除草稿和预发布，选择对应架构且版本码更高的应用。[Release 资产](https://docs.github.com/en/rest/releases/assets)须带 SHA-256 摘要，单包上限 100 MiB。Hub 不存储安装包。
4. 点击下载后，按 [Android 系统要求](https://developer.android.com/reference/android/content/pm/PackageManager#canRequestPackageInstalls())允许 Link 请求安装。客户端核对长度、摘要、包名、版本码和应用签名，再交给系统确认安装。请使用[同一签名](https://developer.android.com/studio/publish/app-signing)覆盖升级，保留原绑定。

## 连接与存储

- **增量更新**　连接 Node 0.11.1 或更新版本时，首次按联系人或房间同步最近一页，以后按身份和会话时间线的游标接收新增消息、回执和任务变化。旧节点沿用分页查询。首次打开某个未缓存的话题或查看更早记录时按需请求。
- **设置期限**　在「节点 → 本地缓存」选择 7、30、90 天或不保存消息，也可以立即清理。默认 30 天，以节点侧消息或状态最后变化时间计算，读取不会续期。每个身份的每位联系人或每个房间最多缓存 100 条。启动、回到前台或刷新时清理过期副本。清理不删除 Node 历史、已读标记和设备凭据。
- **工作进度缓存**　工作区页面会把已经显示的 Codex 或 OpenCode 进度摘要用同一套系统加密存储增量合并，最多 120 条。它只供手机离线查看，不改变原生 Agent 的上下文，也不会把命令权限或待确认请求写入缓存。缓存期限和清理操作与普通消息一致。
- **已读和审批**　打开会话可标记当前已加载的消息为已读。手机按绑定和身份在安全存储保留最近 2048 个已读标记，其他设备独立处理。联系人申请在获准、拒绝或过期后移出工作台，阅读本身不改变权限。
- **离线边界**　缓存逐条写入系统加密存储，启动时可离线查看绑定用户的近期记录。管理其他身份须先重新认证。联系人范围改变后刷新对应缓存。远程撤销绑定会断开连接，无法远程擦除离线手机已有的副本。在手机移除本机绑定可一并删除缓存和已读标记。

- **附件**　会话输入栏的回形针可以选择文件或图片。单个附件最多 32 MiB，手机和 Node 都使用分片流式传输并校验 SHA-256，消息只保存附件编号、类型、大小和摘要。图片可以在消息内预览，文件手机下载后放在 App 私有缓存目录，按「节点 → 本地缓存」的保留天数自动清理。Node 原件保存在私有 `attachments/` 目录，未完成上传一天后清理，远端附件按需从发送节点读取。

- 每个绑定使用独立的 P-256 自签名设备证书和随机路由令牌。提交绑定申请前写入 `flutter_secure_storage`，不保存一次性绑定码。设备证书有效期为一年，到期后需要重新绑定。
- [传输层](lib/channel.dart)通过 WSS 接入 Hub，再使用 TLS 1.3 和 `link.device.v1` 协商端到端通道。Dart TLS 通过一次性 IPv4 回环套接字对接 WebSocket，回环只传输 TLS 密文。先校验固定指纹和证书有效期，再发送绑定或业务内容。
- [会话](lib/session.dart)先订阅后同步，收到带范围的 `sync.changed` 时只刷新受影响联系人，身份或权限变化再刷新快照。断线后退避重连，间隔最长 30 秒，证书不符时停止。待核对提交单独保留在本次运行的内存中。发送结果未知时可手动沿用原 `clientRequestId` 重试。重启后先核对记录，再决定是否重新发送。
- [协议常量](lib/wire.dart)由仓库根目录的 `python scripts/generate_protocol.py` 生成。修改协议时同步更新 Python 和 Dart 绑定。

## 开发与验证

以下命令在仓库根目录执行。本次开发环境为 Flutter 3.44.2、Dart 3.12.2、JDK 17。普通调试构建不需要发布签名。

```bash
cd link_app
flutter pub get
flutter analyze
flutter test
flutter build apk --debug --target-platform android-arm64
```

APK 输出到 `link_app/build/app/outputs/flutter-apk/app-debug.apk`。其他架构可移除 `--target-platform android-arm64` 后重建。

要运行 Dart 与真实 Python 节点的[互通测试](../tests/test_app.py)，先执行 `flutter pub get`，确保 `dart` 在 PATH 中，再回到仓库根目录，使用项目 Python 环境运行以下命令。

```bash
python -m pip install ./link_hub ./link_node pytest pytest-asyncio
python -m pytest -q tests/test_app.py
```

测试启动本机 WSS 中继与临时节点，核对 Dart 设备的指纹和 EC 证书，批准绑定后验证双向 TLS、订阅、提交去重、任务查询和重连。扫码、系统安全存储以及移动网络切换仍需在 Android 真机上验收。

## 内测签名与模拟器验收

签名库只存放在构建机。Android 安装包签名、每台手机的设备证书和服务器 HTTPS 证书各自独立。准备 JDK 17、Flutter、Android SDK 及 Build Tools 35 或以上版本、OpenSSL，在 `link_app` 运行 `flutter pub get`。

签名属性文件使用 [Flutter 的四项配置](https://docs.flutter.dev/deployment/android#sign-the-app)。在 `~/.config/link-app/key.properties` 里分别填写 `storeFile`、`storePassword`、`keyAlias`、`keyPassword`，其中密钥库路径可用绝对路径或相对属性文件的路径。将同一别名的公开签名证书导出为 `~/.config/link-app/link-internal.pem`。可分别用 `LINK_ANDROID_KEY_PROPERTIES`、`LINK_ANDROID_CERT` 指定其他路径。限制私钥库和属性文件为仅所有者可读写，备份时分开保管。升级时复用签名并递增 `pubspec.yaml` 中加号后的数字。

在仓库根目录运行 `scripts/package-android.sh`。脚本构建 ARM64 Release 包，通过 [apksigner](https://developer.android.com/tools/apksigner) 核对签名与证书指纹，检查 ZIP 对齐、架构和调试标志，按版本码输出到 `dist/`。仅在模拟器验证时运行 `scripts/package-android.sh --emulator`，x86_64 安装包放到 `build/link-android/`，不会上传。缺少签名配置时发布构建会失败。分发和回滚见[内测操作步骤](../docs/internal-release.md)。

[Android 端到端测试](../tests/test_android.py)需要已安装 Link、尚未绑定的专用模拟器。建议使用 Android 15、竖屏、默认字号。将 `adb` 和 `dart` 加入 PATH，准备好项目的 Python 测试依赖。用 `python -m pip install pypng` 准备模拟相机。请用专用的相机图片路径，测试会写入并清空该文件。示例使用已经创建的 Android 15 AVD 和专用测试目录，应用需已安装且未绑定。

```bash
mkdir -p build/link-android
chmod 700 build/link-android
export LINK_ANDROID_CAMERA_IMAGE="$PWD/build/link-android/scan.png"
PYTHONPATH=tests python -c 'from test_android import camera_image; camera_image([[False]])'
emulator -avd Link_API35 -port 5580 -camera-back "imagefile:$LINK_ANDROID_CAMERA_IMAGE" -no-snapshot &
# 等待启动并安装未绑定的测试 APK 后运行
LINK_ANDROID_SERIAL=emulator-5580 python -m pytest -q tests/test_android.py
```

设置 `LINK_ANDROID_CHAT=1` 时，测试节点会使用独立的 ACP 测试程序，验证新会话、续聊和自动回复。测试通过 ADB 回环端口连接隔离的 Hub 和 Node，核实双向指纹、MCP 主动追问、App 回复、新建及切换会话、停止后补收、撤销和移除绑定。设置 `LINK_ANDROID_UPGRADE_APK` 为同签名新版 APK 的绝对路径时，会在停止期间执行覆盖安装。测试无需访问生产服务，也不会自动清空现有 App 数据。
