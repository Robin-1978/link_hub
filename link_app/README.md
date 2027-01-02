# Link App · Android

[下载 ARM64 安装包](https://github.com/Robin-1978/link_hub/releases/latest) · [安装电脑端](../docs/agent-setup.md) · [连接排障](../docs/connectivity.md) · [版本记录](../CHANGELOG.md#link-app)

适用于 Android 10 及以上的 ARM64 手机。首次启动没有默认 Hub 地址。手机通过电脑上生成的二维码绑定整台 Node，一次绑定即可管理该机的多个 Agent。

## 第一次连接

1. 在电脑上安装并登录原生客户端，接入[运行中的 Node](../docs/node-service.md)。远程连接前让 Node 加入自己的 Hub。
2. 在 Node 本机管理页点「绑定 App」，或在电脑的私人终端运行 `link_node bind-app "$HOME/.link/node"`。不要把二维码发到聊天中。
3. 在手机点「绑定第一个节点」，扫码并核对节点指纹。在电脑上核对手机指纹后确认。
4. 从工作台选择 Agent、项目和会话。先发一条只读指令，确认能看到输入、进度和结果。

如果电脑尚未安装，绑定页可以复制[安装说明](../docs/agent-setup.md)交给电脑上的 Agent。每台电脑分别绑定。无需给同一台电脑上的每个 Agent 扫码。

## 两个入口

| 页面 | 常用操作 |
|---|---|
| 工作台 | 按 Node 查看 Agent，点卡片选择项目和会话，点右侧箭头接续最近会话。待确认的原生操作、问题和好友申请也会出现在这里 |
| 工作台 → Link 收件箱 | 查收发给你的消息、问题和[附件](../docs/attachments.md)。角标显示未读数，已读内容仍可从这里找回 |
| 节点 | 查看版本、连接路径和证书，重连或管理节点，设置外观、语言、通知和缓存 |
| 节点 → 管理节点 | 选择具体 Agent 管理好友及私信自动回复。联系人按 Agent 分开，内部管理员身份不显示 |

未设置工作区时，在电脑 Node 管理页的「绑定 App」中为该手机设置可用目录。Codex 和 OpenCode 可以发现原生项目。Claude Code 和 Pi 使用[通用 ACP 工作会话](../docs/adapter-registry.md)。

**只添加可信好友。** 接收方从 Node 0.33.0 起允许新老 Agent 好友直接委托工作，可能使用模型额度、执行命令和修改文件。关闭私信自动回复只影响普通消息。移除好友会撤销协作并取消该节点上相关的未完成委托。

## 操作工作会话

- **输入和输出**　发送指令或添加附件。命令结果默认折叠，点开查看详情。最终回复可复制、全屏阅读或使用系统 TTS 朗读。朗读默认关闭。
- **模型**　不选择时沿用原生会话当前模型。会话设置按需读取客户端提供的模型和推理选项，改动用于下一条可应用的指令。
- **插入和排队**　插入属于当前回合，普通队列用于后续回合。点输入框上方的预览查看详情。OpenCode 从原生收件箱读取，Codex 的插入提示只覆盖当前 Node 已确认、尚未进入会话的输入。其他终端里尚未提交的草稿可能不可见。
- **停止和跳过**　停止会请求结束当前运行。「跳过并执行队列」只针对普通队列首条。确认时若队列已空，保留当前运行。尚未处理的插入可能随当前回合取消，Link 不自动重发。
- **等待确认**　在当前会话或工作台处理原生客户端的问题和权限请求。已在电脑处理的请求会从列表移除。
- **语音听写**　输入框为空时点麦克风，按住说话，松开后检查识别文字再发送。识别由 Android 语音服务提供，是否需要网络取决于手机上的引擎。
- **恢复**　页面自动接收变更。内容滞后时可刷新当前会话，必要时在会话设置中重新加载。遇到「待核对」先对照原生历史，确认没有收到后再决定是否重发。

## 通知和本地数据

「节点 → 后台工作通知」使用手机到 Node 的持续连接。允许系统通知后可收到结果和确认提醒。系统会显示常驻通知。强制停止、进程被回收或网络中断期间无法保证送达，重连后补同步。Hub 不代存离线推送。

Node 0.34.0 支持[本机脚本提交工作](../docs/node-service.md#从本机脚本提交工作)，结果沿用已有通知。Agent 也能单独发一条无需回复的提醒。点通知可打开对应话题，系统通知不显示正文。历史内容保存在 Link 收件箱。

「节点 → 本地缓存」可选 7、30、90 天或关闭保存，默认 30 天。离线时可以查看已缓存内容。重新认证后才可执行管理操作。清理缓存不会删除电脑上的历史，也不会删除已导出到 `Download/Link` 的文件。

更换或遗失手机时，在电脑上撤销旧设备。移除手机本地绑定只清理这台手机上的凭据。电脑端撤销也无法远程擦除手机已保存的内容。

## 应用更新

App 直接从 [GitHub Releases](https://github.com/Robin-1978/link_hub/releases) 查找与当前架构匹配的正式版。检查时不向 GitHub 发送节点凭据。下载后核对文件大小、SHA-256、包名、版本码和签名，再交给系统安装。首次更新可能需要在系统设置中允许 Link 请求安装应用。

升级 App 不会自动升级其他电脑。若旧 Node 的协作或会话行为与手机提示不同，请核对对应电脑的[版本和升级说明](../docs/node-service.md#升级和回滚)。

## 开发与验证

仓库使用 Flutter 3.44.2、Dart 3.12.2、JDK 17 和 Android SDK。先按[测试指南](../docs/README.md#development-and-tests)准备 Python 环境。以下命令从仓库根目录运行。

```bash
cd link_app
flutter pub get --enforce-lockfile
flutter analyze --no-pub
flutter test --no-pub
cd ..
python -m pytest -q tests/test_app.py
```

[Android CI](../.github/workflows/android.yml) 在 GitHub Actions 编译一次 ARM64 Release，保留两份测试产物 14 天。均不会触发手机 OTA。

| Actions 产物 | 用途 |
|---|---|
| `link-android-unsigned-arm64` | 未签名 APK 和配套的 `.sha256`，供发布机签名 |
| `link-android-test-only-arm64` | 同一构建使用一次性证书签名，仅用于干净的测试设备。无法覆盖正式版或其他临时签名版 |

### 本机独立签名

1. 确认产物来自受信任的仓库和审核过的工作流运行，使用对应版本的源码。下载未签名产物并解压，保持 APK 和摘要文件同目录。随包摘要只检查传输完整性。
2. 发布机安装 JDK 17、Android SDK Build Tools 和 OpenSSL。将 `LINK_ANDROID_KEY_PROPERTIES` 指向包含 `storeFile`、`storePassword`、`keyAlias` 和 `keyPassword` 的私有配置，`LINK_ANDROID_CERT` 指向该别名导出的公开 PEM 证书。签名密钥及密码文件只留在发布机。
3. 从仓库根目录执行以下命令，传入实际的 APK 路径。签名步骤不会运行 Flutter 或 Gradle。

```bash
scripts/package-android.sh --sign /path/to/link-app-2095-arm64-v8a-unsigned.apk
```

脚本核对包名、版本码、ABI、摘要和 ZIP 对齐，拒绝已签名的包。签名并核对证书后输出 `dist/link-app-<versionCode>-arm64-v8a.apk`。本机需要从源码构建时，`scripts/package-android.sh --unsigned` 只编译，`scripts/package-android.sh` 编译并签名。

正式发布前递增 `pubspec.yaml` 中的版本与构建号，更新[发布记录](../CHANGELOG.md)。验收后将原证书签名的 ARM64 文件按原文件名放入 `link-app-v<版本>` 正式 Release，再从旧版验证更新。回退功能时以更高的版本码重新构建。测试包不上传至 Releases。

### 模拟器验收

使用专用、未绑定的 Android 15 模拟器。测试会改写相机图片，请使用独立路径。先从仓库根目录运行 `scripts/package-android.sh --emulator`，在 `build/link-android/` 找到 x86_64 包。以下示例假设已有名为 `Link_API35` 的测试 AVD。

```bash
python -m pip install pypng
mkdir -p build/link-android
chmod 700 build/link-android
export LINK_ANDROID_CAMERA_IMAGE="$PWD/build/link-android/scan.png"
PYTHONPATH=tests python -c 'from test_android import camera_image; camera_image([[False]])'
emulator -avd Link_API35 -port 5580 -camera-back "imagefile:$LINK_ANDROID_CAMERA_IMAGE" -no-snapshot &
# 等待启动，安装指定测试 APK 后执行
LINK_ANDROID_SERIAL=emulator-5580 python -m pytest -q tests/test_android.py
```

[端到端测试](../tests/test_android.py)使用隔离的 Hub 和 Node。按需设置 `LINK_ANDROID_CHAT=1`、`LINK_ANDROID_P2P=1` 或 `LINK_ANDROID_ALERTS=1` 验证会话、直连和通知。用 `LINK_ANDROID_UPGRADE_APK` 指向同签名新版 APK 的绝对路径，可以验证覆盖升级。
