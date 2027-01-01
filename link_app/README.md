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

[Android CI](../.github/workflows/android.yml) 使用临时测试证书验证构建。正式分发包由持有发布密钥的构建机签名。

### 签名和发布

1. 准备 Android Build Tools 和 OpenSSL。签名属性文件含 `storeFile`、`storePassword`、`keyAlias` 和 `keyPassword`。用 `LINK_ANDROID_KEY_PROPERTIES` 指定属性文件，`LINK_ANDROID_CERT` 指向同一别名导出的公开 PEM 证书。密钥库和密码文件留在仓库外，限制访问并分别备份。
2. 更新 `pubspec.yaml` 的版本和递增构建号，更新[发布记录](../CHANGELOG.md)，提交并推送。运行 `scripts/package-android.sh`，脚本校验签名、架构和 ZIP 对齐，生成 `dist/link-app-<versionCode>-arm64-v8a.apk`。
3. 验收后将同签名 ARM64 包按原文件名上传到 `link-app-v<版本>` 正式 Release。核对摘要，从旧版检查更新并测试安装。需要回退功能时用更高版本码重新构建。模拟器包仅在本机测试。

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
