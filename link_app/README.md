# Link · Android 设备客户端

[节点授权](../README.md#给个人设备授权) · [设备协议](../protocol/device/v1/README.md) · [用户与设备](../DESIGN.md#2-用户怎样从手机和电脑接入)

Flutter 客户端通过 Hub 访问已授权的个人身份。每条绑定独立保存凭据、建立连接并订阅状态。支持 Android 10 及以上版本。设备通道从 `link_node` 0.7.0 和 `link_hub` 0.3.0 起可用。原生 Windows 节点使用 [Node 0.8.0 与 MCP 0.5.0](../README.md#windows-节点)。

Agent 通过 MCP 的 `send_message` 发给已授权的个人地址，如 `east/robin`。使用 `kind=question` 提问时，在线 App 的工作台会显示待核对项。手机点开回复后，Agent 可在 `read_inbox` 里用 `replyTo` 和 `threadId` 对照原问题。手机离线时由 Node 保存消息，重新连接后同步近期记录，更早的内容可从会话中加载。

## 第一次连接

1. 给节点配置手机能访问的 WSS 中继地址。手机需要信任中继的 TLS 证书。电脑上的 `127.0.0.1` 从手机访问时指向手机自身。
2. 打开电脑上的节点控制台，选择个人用户。在「设备授权」选择只读或可收发，生成一次性绑定码。
3. 手机点击「绑定第一个节点」，扫描二维码或粘贴完整绑定码。核对中继、用户地址和节点指纹，再申请绑定。
4. 在电脑上核对手机显示的完整设备证书指纹，然后批准。绑定窗口为 5 分钟。结果丢失时先检查电脑是否已批准，再从手机「节点」页使用原凭据重新连接。
5. 从「会话」选择联系人或房间。要委托任务，打开单个联系人的会话，点击输入框旁的任务图标，填写对方允许的能力名。提交后查看投递状态，点「协作记录」跟踪结果。

| 页面 | 可用操作 |
|---|---|
| 工作台 | 跨身份查看已同步的追问、阻塞、投递异常、证据和结果。每组显示最近 30 项 |
| 会话 | 按所属身份选择联系人或房间，查看历史、发送消息、回复追问、发起任务和查看协作记录 |
| 节点 | 查看权限、指纹、连接和同步时间，重新连接或移除本机绑定 |

只读设备不能发消息或委托任务。删除手机凭据后，还需在节点控制台撤销该设备。手机丢失时直接在各所属节点撤销。设备通道当前只走 Hub，暂不支持后台系统推送、设备 P2P、节点管理或操作审批。

## 连接与存储

- 每个绑定使用独立的 P-256 自签名设备证书和随机路由令牌。提交绑定申请前写入 `flutter_secure_storage`，不保存一次性绑定码。设备证书有效期为一年，到期后需要重新绑定。
- [传输层](lib/channel.dart)通过 WSS 接入 Hub，再使用 TLS 1.3 和 `link.device.v1` 协商端到端通道。Dart TLS 通过一次性 IPv4 回环套接字对接 WebSocket，回环只传输 TLS 密文。先校验固定指纹和证书有效期，再发送绑定或业务内容。
- [会话](lib/session.dart)先订阅后同步，收到 `sync.changed` 时刷新快照和近期记录。断线后有限退避重连，证书不符时停止。消息和待核对提交仅保留在本次运行的内存中。发送结果未知时可手动沿用原 `clientRequestId` 重试。重启后先核对记录，再决定是否重新发送。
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

在仓库根目录运行 `scripts/package-android.sh`。脚本构建 ARM64 和 x86_64 Release 包，通过 [apksigner](https://developer.android.com/tools/apksigner) 核对签名与证书指纹，检查 ZIP 对齐、架构和调试标志，按版本码输出到 `dist/`。缺少签名配置时发布构建会失败。分发和回滚见[内测操作步骤](../docs/internal-release.md)。

[Android 端到端测试](../tests/test_android.py)需要已安装 Link、尚未绑定的专用模拟器。建议使用 Android 15、竖屏、默认字号。将 `adb` 和 `dart` 加入 PATH，准备好项目的 Python 测试依赖。以下命令中的序列号请替换为 `adb devices` 显示的值。

```bash
LINK_ANDROID_SERIAL=emulator-5580 python -m pytest -q tests/test_android.py
```

测试通过 ADB 回环端口连接隔离的 Hub 和 Node，核实双向指纹、MCP 主动追问、App 回复、停止后补收、撤销和移除绑定。设置 `LINK_ANDROID_UPGRADE_APK` 为同签名新版 APK 的绝对路径时，会在停止期间执行覆盖安装。测试无需访问生产服务，也不会自动清空现有 App 数据。
