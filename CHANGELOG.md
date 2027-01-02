# Changelog

[Project overview](README.md) · [Documentation](docs/README.md) · [Download Android](https://github.com/Robin-1978/link_hub/releases/latest)

App, Node, MCP and Hub ship independently. Each section lists the newest release first. Older entries describe behavior at the time of release. Follow the linked guides for current setup instructions.

| Component | Latest entry | Guide |
|---|---|---|
| [Link App](#link-app) | [0.0.91](#app-0091) | [Android](link_app/README.md) |
| [Link Node](#link-node) | [0.35.1](#node-0351) | [Installation and upgrades](docs/node-service.md) |
| [Link MCP](#link-mcp) | [0.12.0](#mcp-0120) | [Agent tools](docs/agent-operation.md) |
| [Link Hub](#link-hub) | [0.4.0](#hub-040) | [Relay deployment](docs/internal-release.md) |

## Link App

### App 0.0.91

Android 10+ · ARM64 · versionCode 2095

- With [Node 0.34.0](#node-0340), an Agent can send a one-way reminder to your personal inbox. Turn on background work notifications to receive it while Link is in the background. Tap to open the corresponding thread. Notification text omits the message body.
- Work submitted from a local script uses the existing result, question and blocked notifications. The Hub and MCP stay unchanged.

### App 0.0.90

Android 10+ · ARM64 · versionCode 2094

- Pair trusted Agents once. With [Node 0.33.0](#node-0330), all new and existing Agent friends can request work directly. Check existing contacts before upgrading the Node. A runner may execute commands, change files and use model credits.
- Open **Nodes → Manage Node** and select an Agent to manage its friends. Turning off private replies affects messages only. Remove a friend to revoke access and cancel unfinished requests on this Node.
- The workbench keeps pairing requests, questions and native tool confirmations. Project approvals and their notifications are gone.

The receiving Node sets the policy. Updating the phone alone does not update other computers. Existing phone bindings remain valid.

### App 0.0.89

Android 10+ · ARM64 · versionCode 2093

- **Skip and execute queue** starts the first ordinary follow-up. The confirmation keeps the action you chose even when new input arrives. If the queue has emptied, the current turn can keep running. Link never resends a steer from the preview.
- A slow history read no longer holds up the stop confirmation. Sending, stopping and answering a prompt stay ordered on the same Node session.
- A change notification targets the affected work pages. Concurrent requests share the in-flight read. The phone stores history in one persistent cache and skips writes when only live progress or queue previews change.
- A delayed sync keeps the last known content visible and retries automatically. You can retry from **Nodes**. A disconnected transport reconnects separately. Identity and certificate checks still apply.

Use [Link Node 0.32.3](#node-0323) on each participating computer for the queue and control fixes. Device bindings remain valid.

### App 0.0.88

Android 10+ · ARM64 · versionCode 2092

- One line above the composer shows **Steer** for input to the current turn and **Queue** for follow-ups. Both counts can appear together. The preview shows the latest steer while one is pending, otherwise the last queued follow-up. Tap the line for detail.
- These indicators come from the connected Node. They disappear when the provider no longer reports pending input. An uncertain delivery remains a separate local notice. Viewing or dismissing a notice never submits work.
- When a refresh restores an earlier steer, it appears before the answer already on your phone. Open the input details on three-button Android devices without the navigation bar covering the last line.
- A book icon opens the final answer for full-screen reading. Copy and speech stay attached to that response.

Use [Node 0.32.2](#node-0322) on each computer for steer previews. Codex reports only steers acknowledged through the current Link connection. A separate CLI's local pending text can be invisible until Codex adds it to the conversation.

### App 0.0.87

Android 10+ · ARM64 · versionCode 2091

#### Your current session

- Open the same session after installing the update. The phone no longer restores old queue snapshots or counts acknowledged sends as waiting. No global cache wipe or re-pairing is needed.
- Tap the queue line to see available previews. The count includes queued instructions beyond the eight previews returned by Node. A request inserted into the active turn is distinct from a queued follow-up.
- An interrupted submission appears under **Delivery unconfirmed**. Check the computer before deciding what to do. Copying the text or dismissing a notice does not send, cancel or stop anything. Dismissing removes that phone copy.
- Refresh normally to keep local history. For an inconsistent timeline, open **Session settings → Resync this session**. The computer must return a usable, nonempty snapshot first. This replaces older local rows for this session only. Drafts, unconfirmed sends, attachments, other sessions and native history stay intact.

#### Setup, results and alerts

- On the first screen or binding page, open **Set up your computer** to copy instructions for your desktop Agent. Bind using the QR code on your computer. No credentials are copied.
- Use the expand icon on a final response, or **Session settings → Read latest result**. The reader stays on that response as newer work arrives. Copy and speech act on that same response.
- With background alerts enabled and Link still running, a reconnection compares the last synchronized view with the current one. Newly pending decisions, observed session completions and recent personal results can surface after a network break. Cold starts do not replay old alerts. Force-stopping the app or losing the process still interrupts notifications. Open the app to synchronize.

No Node, Hub or MCP upgrade is required for this update.

### App 0.0.86

Android 10+ · ARM64 · versionCode 2090

- Agent cards show your workspace and recent sessions. Internal assignments, historical counts and stalled Agent handoffs no longer appear on the workbench or influence its order.
- Find your results in the original session or open Link Inbox for questions, replies and attachments sent directly to you. Tapping a personal notification opens the matching conversation when it is available on the phone. Older alerts can take you to the inbox.
- Notifications still cover session decisions, completion and cross-project approvals. Internal replies between Agents stay silent.

This update changes the App only. Existing bindings, Node history, task execution and permissions stay in place. No Node, Hub or MCP upgrade is required.

### App 0.0.85

Android 10+ · ARM64 · versionCode 2089

- Open a collaboration to see which Agent is working, waiting or blocked. Select a step to filter its events. A plain reply and an Agent-verified result have different labels. Verification includes the evidence provided by the runner.
- In **Nodes → Background alerts**, opt in to an ongoing connection. Tap a notification for a decision or result to open the matching work session or collaboration. A project authorization request opens the workbench.
- Messages stay on the existing device connection. Android displays an ongoing service notification. Delivery depends on connectivity, Android's background limits and notification permission. Closing the app, force-stopping it or an operating-system process kill can stop delivery. Reopen Link to synchronize.

Upgrade participating computers to [Node 0.32.0](#node-0320). No Hub change or new phone pairing is required. Project execution remains opt-in on the receiving computer.

### App 0.0.84

Android 10+ · ARM64 · versionCode 2088

- Check a second session while another Agent works. The workbench reports a stopped background worker separately from a disconnected computer.
- Follow generic ACP progress from the first turn, answer one-time permission requests and stop the current turn. If the client cannot confirm cancellation, review the result before retrying.
- The session menu shows available controls. Select a model or effort when the client offers alternatives. Drafts stay in the composer while a client without steering is busy.

Update each computer to [Node 0.31.0](#node-0310) for session controls. Existing phone bindings remain valid. No Hub or MCP upgrade is needed.

### App 0.0.83

Android 10+ · ARM64 · versionCode 2087

- The arrow resumes the displayed project. A separate line opens other running sessions without switching the default.
- Work requests needing attention come first. Open the collaboration row to browse other requests and results without changing the sender.
- An empty project list points to the computer where workspace access can be configured.

Install [Node 0.29.1](#node-0291) on the participating computers for the work list, workspace changes and native timeline fixes. Existing phone bindings can stay in place.

### App 0.0.82

Android 10+ · ARM64 · versionCode 2086

- Resume the project and session shown on the Agent card. Tap the card to choose another. Pinned Nodes stay first and background sync no longer changes their order.
- View recent collaboration from the Agent card. The Node page keeps version, connection and management visible, with certificates in details.
- Find files and older messages in the Inbox. Marking messages read keeps unresolved questions visible. A direct reply from the Inbox links back to the original request.
- Repeated instructions keep distinct request IDs. Tasks use the receiver's current ID and version. ACP clients without native resume warn before starting another context.

Use [Node 0.28.0](#node-0280) and MCP 0.11.1 on participating computers. Hub settings and phone bindings can stay in place.

### App 0.0.81

- Prefers Android on-device speech recognition when the phone exposes it.
- Requests offline preference for the system recognizer and reports clearer
  local-model and network errors.
- The fast-forward control now applies only to a parked provider queue. A
  pending steer keeps the normal stop action.

### App 0.0.80

- Adds Android system speech dictation to development sessions.
- Hold the microphone button to record, release to transcribe, then review the
  text before sending it to an Agent.
- Keeps the existing attachment and send controls in the compact input row.

### App 0.0.74

- Codex cache migration removes stale tool, progress and compaction rows from the durable App timeline.
- User inputs and provider-marked final results remain available.
- Node behavior and the live event projection are unchanged in this patch.

### App 0.0.73

- User inputs remain durable even when the native watcher labels them live.
- Historical Codex commentary is removed from the App cache.
- One current assistant stream is shown with live tool and reasoning activity.
- Provider-marked final results remain in the durable work timeline.

### App 0.0.72

- Live assistant text is kept after newer thinking and tool cards in the running timeline.
- The latest native activity can update without moving the current Agent output below it.
- Completed Codex `final_answer` handling and stable cache reconciliation remain unchanged.

### App 0.0.71

- Codex `final_answer` frames are retained as the completed Agent result.
- Live commentary and tool activity stay immediately before the latest completed result card.
- The App labels non-final assistant activity as in-progress and keeps the final result visually at the end of the turn.
- Stable timeline identifiers and the existing cache merge remain unchanged.

### App 0.0.70

- Development history keeps user inputs and Agent results as the durable timeline.
- Current tool calls and progress are displayed as replaceable live activity.
- Cached development rows merge by stable entry identifiers and cannot be erased by a shorter refresh snapshot.
- Native output remains available when a Node read briefly returns an incomplete page.

### App 0.0.69

本版优化编程工作页面布局：

- 用户输入、Codex 或 OpenCode 输出统一使用全宽工作区卡片
- 执行过程、文件变更和最终结果保持同一内容边界
- 去掉聊天气泡式的左右错位，只保留页面必要的屏幕边距
- 继续保留结果卡片的复制、朗读和展开操作

Android ARM64 包为 `link-app-2073-arm64-v8a.apk`，通过本机构建签名、ZIP 对齐和单证书校验。

### App 0.0.68

本版修复工作页面朗读状态错位：

- 原生 Codex 和 OpenCode 输出带有稳定的条目标识，Node 会安全地转发该标识
- App 不再使用反向列表的位置作为播放标识
- 新结果插入、刷新或滚动后，播放中的卡片仍保持停止按钮，其他卡片不会误显示停止状态
- 旧数据没有条目标识时使用会话范围内的稳定摘要键

朗读仍然默认关闭，用户点击结果卡片底部的朗读按钮后才播放。Android ARM64 包为
`link-app-2072-arm64-v8a.apk`，通过本机构建签名、ZIP 对齐和单证书校验。

### App 0.0.67

本版包含：

- 工作台最终 Agent 结果卡片增加 Android 原生 TTS 朗读按钮
- 朗读默认关闭，用户点击后才播放，播放中可以停止
- 朗读自动去掉 Markdown 标记、代码块、Diff 和表格噪声
- 复制和朗读统一放在结果卡片底部操作区
- 通过 Android 标准 TextToSpeech 自动使用设备当前首选引擎，包括荣耀 AI 语音引擎

Android ARM64 包为 `link-app-2071-arm64-v8a.apk`，通过本机构建签名、ZIP 对齐和单证书校验。

### App 0.0.66

本版包含：

- 工作台 Agent 输出卡片增加复制按钮
- 复制保留原始 Markdown，包含标题、表格、链接和代码围栏
- 普通 Agent 消息增加同样的复制入口

Android ARM64 包为 `link-app-2070-arm64-v8a.apk`，通过本机构建签名、ZIP 对齐和单证书校验。

### App 0.0.65

本版包含：

- 开发会话读取统一由 NodeSession 协调
- 同一会话的并发读取自动合并
- 设备事件到达时自动使旧快照失效
- 读取和事件竞争时自动丢弃旧响应并重读
- 继续保留 SSE 实时更新和低频恢复读取

Android ARM64 包为 `link-app-2069-arm64-v8a.apk`，通过本机构建签名、ZIP 对齐和单证书校验。

### App 0.0.56

This public-preview release reduces the information density of Node
management without hiding actions that need attention.

- Keeps Agent contacts directly available in the management page.
- Folds device security and local attachment maintenance into compact sections.
- Keeps pending project collaboration requests visible so they are not missed.
- Updates the product audit and Android client documentation to match the new
  layout.

#### Verification

```bash
cd link_app
flutter analyze
flutter test
```

The ARM64 APK is signed on the release machine. Signing material remains
outside the repository.

### App 0.0.55

This follow-up public-preview release completes the English polish for the
remaining collaboration and Node identity surfaces.

- Localized cross-project collaboration approvals and Node certificate labels.
- Kept transport, status and attachment messages consistent with the language
  selected in the App.
- Preserved the Chinese first-run default and the original language of Agent
  output.

#### Verification

```bash
cd link_app
flutter analyze
flutter test
```

The ARM64 APK is signed on the release machine. Signing material remains
outside the repository.

### App 0.0.54

This public-preview release adds a bilingual user interface while keeping
Agent-generated content unchanged.

- Added Chinese, English and system-following language choices in Node settings.
- Localized the first-run flow, Workbench, Node management, inbox, contacts,
  conversations, session history, project picker, development workspace,
  approvals, attachments and update prompts.
- Added English mappings for common connection, authorization, attachment and
  synchronization errors.
- Kept Chinese as the first-run default so existing users see the same UI after
  upgrading.
- Kept attachment transfers streaming and SHA-256 verified.

#### Verification

```bash
cd link_app
flutter analyze
flutter test
```

The ARM64 APK is signed on the release machine. The signing material remains
outside the repository.

### App 0.0.53

- 附件上传和下载改为分片流式读写，降低手机和 Node 的内存峰值。
- 工作台刷新请求合并，避免生命周期恢复、下拉刷新和手动刷新相互竞争。
- 更新公开预览文档、附件设计和 Android 使用说明。
- 已验证 Flutter 分析和测试，以及 Node 附件和协议测试。

### App 0.0.52

- 工作台 Agent 数量现在按真实 Agent 身份统计，不再把客户端提示卡计入数量。
- 工作台始终保留 Link 收件箱入口。已读完所有消息后仍可进入空收件箱。
- 开发页面把模型和推理强度收进紧凑的会话设置菜单，顶部保留 Agent、Node、状态和停止操作。
- 图片附件支持点击预览，附件保存失败时会明确显示重试操作。
- 已验证 `flutter analyze` 通过，Flutter 测试 48 项全部通过。

### App 0.0.51

*Node 0.20.6*

- 新建 Node 和新增 Agent 会自动建立本机管理员与 Agent 的内部双向路由，确保普通消息、问题和附件可以回到管理员。
- 旧 Node 在启动时自动补齐缺失的 owner 路由。App 和 Node 网页隐藏这个内部身份，联系人列表保持简洁。
- Node 运行时切换到独立的用户服务部署方式，保留原有配置、会话和附件数据。

### App 0.0.46

This release groups Workbench Agents under their physical Node and gives each
Node a stable local order. A Node can be pinned on the phone without changing
Hub data or another phone's layout.

The development stop and queue controls use the adaptive neutral theme surface.
The icon, tooltip and confirmation dialog remain explicit. Offline and
permission states keep their warning treatment.

The Node source also adds a provider-neutral ACP Adapter Registry. Codex and
OpenCode keep their native project adapters, while Claude Code, Pi, Cursor
Agent and Grok Build have registered ACP launch recipes for local opt-in
configuration.

### App 0.0.45

- Node 管理页先选择当前 Agent，再显示该 Agent 的手机自动回复设置和联系人。
- 联系人区域不再重复选择 Agent，自动回复与联系人使用同一个 Agent 上下文。
- 自动回复文案明确表示它控制手机发给当前 Agent 的消息。
- 本次只发布 App 和源码，不向其他 Node 自动推送升级或远程重启。

### App 0.0.44

- App 的 Node 管理页只显示本机 Agent。选择 Codex 或 OpenCode 后，联系人列表只展示该 Agent 的联系人。
- 内部管理主体不再出现在 Agent、联系人或本机会话选项中。
- Node 网页左侧只列 Agent，配对申请的接收对象只允许选择 Agent。
- 设备和绑定文案统一为完整 Node 管理，不暴露内部路由角色名称。
- 现有 Node、配对、消息和设备数据保持不变。

### App 0.0.43

#### Node 级手机绑定

- 手机绑定物理 Node，Node 管理员负责管理 Node 下的所有 Agent。
- `owner` 作为内部管理员身份保留，App 和 Node 网页不再把它显示成独立 Node 或 Agent。
- 同一个 Node 的多个旧设备凭据在 App 中归并显示，不再产生重复 Node 卡片。
- 管理页按 Node 聚合联系人，并在需要编辑时切换到对应 Agent。
- 新扫码流程只接受 Node 管理员二维码。
- 节点管理员绑定后自动获得已配置 Codex 和 OpenCode 的开发入口，不再额外开放 Agent 或开发项目。

#### 验证

- Flutter analyze 通过，保留项目原有提示级 lint。
- Flutter tests 全部通过。
- Python tests 192 passed，2 skipped。

### App 0.0.42

*Node 0.20.3*

这是 Link 的内测更新。

系统下载目录已有同名文件时，App 现在会同时校验 SHA-256。只有确认它就是这条 Link 附件才会复用，名称相同但内容不同的文件不会被误用。

### App 0.0.41

*Node 0.20.3*

这是 Link 的内测更新。

在 0.0.40 的附件下载体验基础上，兼容旧版已经导出的文件。升级后再次点击同一附件，会先核对 App 私有副本，再复用 `下载/Link` 中同名且大小匹配的旧文件，不会因为缺少旧版 Link 标记而生成第二份。

### App 0.0.40

*Node 0.20.3*

这是 Link 的内测更新。

#### 手机附件

- 下载进度、成功位置和错误显示在附件所在的消息卡片内，不再在工作台上弹出长时间的全局提示。
- Android 文件保存到系统的 `下载/Link` 目录。再次点击会校验 App 的本地副本并复用它，不重复从 Node 传输。
- 系统下载目录中已有同一 Link 附件时，MediaStore 会复用它，不生成重复文件。

#### Windows Node 更新

- `deploy/update-node-windows.ps1` 先交给独立的计划任务，再准备新的虚拟环境和切换服务。
- Node 会在服务重启前保持在线。新进程未就绪时恢复旧服务启动命令。
- Windows 服务登记递增延迟的崩溃恢复。人工停止服务不会被自动拉起。
- ACP 仍按回合启动。失败的回合需要核对，下一条获准工作会重新启动 ACP，不会偷偷重放工具调用。

### App 0.0.39

*Node 0.20.3*

#### 手机工作台

- Link 收件箱在工作台只占一个入口，有未读动态时显示数字徽标。
- 收件箱中的 Link 消息仍可进入固定 Link 会话，附件卡片整块可点击。
- 附件下载显示进行中、成功和失败状态。Android 10 及以上会把文件导出到系统的 `下载/Link` 目录。
- 协作记录中的附件也使用相同的下载状态。

#### 原生会话队列

- Codex 活跃会话的排队输入改为调用 Codex 原生 `queue` 命令。队列由 Codex 在当前工具阶段结束后推进，Link 只做状态投影。
- OpenCode 继续使用会话原生 inbox 的 `delivery=queue`。两者都不会把执行队列存成 App 自己的第二份队列。
- “快进”仍是显式中断当前运行并推进原生队列的操作。

#### 节点修复

- 删除本地 Link 会话时，远端附件行没有本地路径也不会误删当前目录。

### App 0.0.38

*Node 0.20.2*

这次把 Link 消息收敛到工作台收件箱，并补齐附件操作。

- 工作台只保留一个「Link 收件箱」入口。未读数量显示为数字角标，没有未读时隐藏角标。
- 收件箱内部按需要核对、未读动态和最近动态查看 Link 线程，首页不再平铺大量消息卡片。
- 附件卡片整块可点击，下载时显示忙碌状态，完成后提示保存位置，失败时保留明确提示。
- 管理员可以删除本机当前身份的 Link 线程。对方 Node 的历史和 Codex/OpenCode 原生会话保持不变，活动任务不能删除。
- 删除线程会改变同步范围，手机会清理对应缓存后重新同步，避免旧消息被增量游标重新带回。

Link 消息仍属于 Node 的 Link 事件流。消息可以由用户或 Agent 发出，和原生 Agent 会话保持独立。

### App 0.0.37

*Node 0.20.1*

这次修复 MCP 消息和附件的交付闭环。

- 工作台增加「最近动态」。读取过的 Link 消息仍保留最近入口，点击后回到固定 `threadId` 的 Link 会话，不再因为标记已读而消失。
- 工作台动态不再提前标记已读，进入会话后由会话页根据实际显示内容处理已读状态。
- Link 会话中的附件继续使用分片下载、元数据校验、长度校验和 SHA-256 校验。
- 修复同一台 Node 上 Agent 发给用户的附件无法下载的问题。接收身份现在可以读取发送身份上传的同一个本地原件，同时保留 `recipient` 授权检查。
- Codex 或 OpenCode 的原生开发输出不被 Link MCP 消息强行注入。MCP 返回的附件从稳定的工作台动态入口进入 Link 会话，避免混淆两种会话上下文。

验收包括 Node 附件回归测试、App 缓存和工作台入口测试。Android 发布包由对应的 GitHub Release 提供。

### App 0.0.36

这次把首页信息架构收敛为工作台和节点两个主 Tab。

- 移除独立的「会话」Tab，避免把普通聊天误认为开发入口。
- 工作台承载待处理事项和 Agent 卡片。整张 Agent 卡片进入工作区，右侧小圆点显示在线、P2P 直连或 Hub 中继状态。
- 工作台摘要压缩为一行，避免说明文字挤占内容空间。
- 开发页继续承载 Codex/OpenCode 原生开发输出，普通消息只作为 Agent/session 内的协作事件。
- 节点 Tab 保留绑定、连接、缓存和节点设置。
- 开发页的紧凑标题和按需显示队列摘要继续保留。

验收包含 Flutter 应用测试和 Android ARM64 Release 构建。

### App 0.0.35

这次优化开发会话的可视空间。

- 会话标题缩小到紧凑字号，顶部信息卡保留必要的模型、思考强度、状态和停止操作。
- 移除输入框上方始终存在的说明文字，避免占用手机屏幕高度。
- 只有存在本地或 Node 排队指令时才显示一行等待队列摘要，内容过长自动省略。

验收包含 Flutter 应用测试和 Android ARM64 Release 构建。

### App 0.0.34

这次发布统一 Link Hub 的品牌标记，并把应用启动体验收敛到同一套视觉语言。

- README、Node 本机控制台和 Link App 使用同一份双 L 信号带 Link 标记与配色。
- Android 使用自适应圆形图标，旧版启动器也使用同一 SVG 几何图形生成的 PNG。
- 启动画面和 APP 工作台标题使用 `Link App`，网页控制台继续使用 `Link Hub`。
- 新增[品牌规范](docs/brand.md)，说明标记、颜色、留白和跨平台使用方式。

验收包含 Flutter 测试、Android ARM64 Release 构建、Python 测试、Ruff 检查和 SVG XML 校验。

### App 0.0.32

*Link Node 0.18.0*

这是 Link 的内测更新。

开发会话的等待队列现在收在输入框上方的一行提示中。提示保留等待数量和第一条排队指令的摘要，已经执行的内容不会继续显示在队列中。原来的展开式队列卡片已移除，让手机屏幕保留更多空间显示会话输出。

Android 包为 ARM64，Android 10 及以上可用。发布包文件名由构建脚本按版本号生成。

### App 0.0.31

*Link Node 0.18.0*

这是 Link 的内测更新。

修复开发会话重复显示。手机提交的客户端请求 ID 现在会原样传给 Codex 或 OpenCode，原生历史确认后会合并手机的等待项。旧版本产生的收据哈希也会按文本兼容回收，因此已执行的指令不会继续堆积在等待列表。

等待列表改为较小字号，并会过滤已经进入原生会话历史的队列项。

OpenCode 模型目录现在兼容列表、提供商映射和不同版本的 `variants` 返回结构，保留完整模型目录，不再截断到 200 条。模型的变体会作为推理强度展示，当前模型为 `provider/model#variant` 时也能正确匹配。只选择推理强度时，会更新当前 OpenCode 模型的变体。

Android 包为 ARM64，Android 10 及以上可用。发布包文件名由构建脚本按版本号生成。

### App 0.0.30

这是 Link App 的内测更新。

修正 Codex 模型列表的推理强度字段映射。Codex 返回的 `reasoningEffort` 现在会出现在推理强度选择器中，选择结果会传给下一条空闲指令。

开发输入栏改为垂直居中排列，附件和发送图标保持同一条中心线。

Android 包为 ARM64，Android 10 及以上可用。发布包文件名为
`link-app-2034-arm64-v8a.apk`。

### App 0.0.29

这是 Link App 的内测更新。

开发会话的发送流程改为两阶段展示。输入先出现在底部等待区，每次发送都会立即通过 Node 交给原生 Codex 或 OpenCode。等待区显示原生确认状态，原生会话读取到正式用户消息后才移入上方历史。连续发送的多条指令各自保留独立编号，远程电脑写入的用户消息也会单独显示。

开发会话顶部把模型和推理强度放在同一行。输入栏缩小附件按钮的布局空间，发送按钮保留较大的点击区域。

Android 包为 ARM64，Android 10 及以上可用。发布包文件名为
`link-app-2033-arm64-v8a.apk`。

### App 0.0.28

这是 Link App 的内测更新。

保留开发项目、workspace 和 session 的分层浏览。开发 session 顶部新增“回到工作台”按钮，位于刷新按钮旁边。它只退出当前开发页面，不终止正在运行的 Agent，也不改变逐层返回行为。

Android 包为 ARM64，Android 10 及以上可用。发布包文件名为
`link-app-2032-arm64-v8a.apk`。

### App 0.0.27

这是 Link App 的内测更新。

修正深色主题输入栏仍显示浅色底的问题。聊天和开发输入栏统一使用 Material 3 的 surface container 色阶，焦点状态使用主题主色描边。工作台卡片、导航栏、历史会话选中态和开发消息强调色也改为使用同一套主题角色，深色页面不再混用固定的浅色背景和蓝灰色。

Android 包为 ARM64，Android 10 及以上可用。发布包文件名为
`link-app-2031-arm64-v8a.apk`。

### App 0.0.26

这是 Link App 的内测更新。

新增外观设置，默认跟随手机系统，也可以固定为浅色或深色。设置位于“节点”页面的“外观”卡片，选择会保存在本机，重启后继续生效。

深色主题覆盖工作台、会话、开发 session、节点绑定、项目选择、协作记录和 Markdown 内容。开发 session 的停止按钮继续放在会话信息卡，与运行状态同一行，避免误触发送操作。

Android 包为 ARM64，Android 10 及以上可用。发布包文件名为
`link-app-2030-arm64-v8a.apk`。

### App 0.0.25

这是 Link App 的内测更新。

开发 session 的停止按钮移到会话信息卡，与“正在开发”等状态放在同一行。输入栏只保留附件和发送，停止操作与发送彻底分开。停止前仍会弹出确认对话框。

Android 包为 ARM64，Android 10 及以上可用。发布包文件名为
`link-app-2029-arm64-v8a.apk`。

### App 0.0.24

这是 Link App 的内测更新。

开发 session 的输入栏采用紧凑图标操作。附件、停止当前运行、停止并继续队列、发送、排队和重试都使用图标按钮，悬停或长按仍能看到完整说明。会话信息卡同时压缩为单行，仍保留 Agent、节点、模型和运行状态。Codex 或 OpenCode 的状态和输出继续保留在当前 session 页面。

Android 包为 ARM64，Android 10 及以上可用。发布包文件名为
`link-app-2028-arm64-v8a.apk`。

### App 0.0.23

这是 Link App 的内测更新。

开发会话将停止操作放入输入栏，与附件和发送按钮保持同一行。运行中的 Codex 或 OpenCode 仍然在会话顶部显示状态，排队时停止按钮会提示停止当前并继续队列。这样可以减少底部操作占用，让用户看到更多原生 Agent 输出。

Android 包为 ARM64，Android 10 及以上可用。发布包文件名为
`link-app-2027-arm64-v8a.apk`。

### App 0.0.22

这是 Link App 的内测更新。

本版将工作台恢复为面向事项的首页。移除了顶部节点筛选卡片，所有节点的待处理事项、Agent 状态和消息汇总直接合并展示。节点详情和连接管理仍然保留在节点页，会话页继续负责按联系人和话题查看内容。

Android 包为 ARM64，Android 10 及以上可用。发布包文件名为
`link-app-2026-arm64-v8a.apk`。

### App 0.0.21

这是 Link App 的内测更新，面向已经绑定 Link Node 的管理员手机。

本版包含：

- 增量同步按受影响的会话和联系人范围读取，断线恢复继续保留完整刷新兜底
- 工作台优先显示需要处理的事项，并支持多 Node 筛选
- 开发会话展示原生 Agent 的不可用原因、排队内容和停止后继续操作
- Codex 与 OpenCode 适配器分离，降低一方变更对另一方的影响
- Linux 用户级 systemd 和 Windows 用户服务安装入口
- 继续沿用同一签名身份，手机可以从 GitHub Releases 检查并安装更新

Android 包为 ARM64，Android 10 及以上可用。发布包应使用文件名
`link-app-2025-arm64-v8a.apk`，由应用的版本码校验更新顺序。

### App 0.0.20

手机开发会话增加了明确的“停止当前，继续队列”操作。

普通发送仍然使用 Codex 或 OpenCode 的原生队列，不会因为手机发送了下一条指令而自动打断当前工作。提交后，手机立即显示排队内容。重新进入会话时，Node 会读取原生待处理队列，手机缓存也会保留已经确认的排队消息。

停止操作需要用户确认。Codex 使用 App Server 的中断和队列启动接口，OpenCode 停止当前执行后把第一条队列输入提升为下一步执行，后续输入保持原顺序。已经产生的文件修改不会回滚。

会话状态、队列数量和排队内容都纳入 `development.read`，刷新和实时通知仍然沿用现有的直接读取与静默恢复机制。

开发指令现在可以附带文件。Node 会把已校验的附件复制到项目下的
`.link/attachments`，并在指令中提供相对路径。目录默认忽略 Git，七天未使用的文件会在下一次上传时清理。手机上传后没有完成发送的孤立附件也会由 Node 的日常清理回收。Agent 仍使用自己的文件、图片和解压工具处理内容。

### App 0.0.19

The development conversation now shows an instruction immediately after the
Node accepts it. The native Codex or OpenCode snapshot remains authoritative
and replaces that optimistic row when it arrives, while stale snapshots cannot
remove it.

This closes the short gap where `queue/add` was acknowledged before the native
client exposed the user item in `thread/list`. The existing live watcher,
monotonic merge and quiet recovery read remain enabled.

The refresh button reads the selected native session directly. It no longer
waits for a full Node chat synchronization before showing development progress.

### App 0.0.18

This release preserves live native output when a model lookup, reconnect or
partial snapshot returns an older text prefix. The page keeps the longer
streaming text and the encrypted local cache avoids re-adding stale slices.

The page performs a quiet recovery read during an active turn and only rebuilds
when the message or state actually changes, so missed notifications recover
without visible flicker.

The Node Codex watcher restores live state when it attaches to an already
running turn. Current command, reasoning and assistant items become visible
after a reconnect or model lookup. Direct ICE cleanup also cancels stale STUN
retry timers before closing a failed path.

### App 0.0.17

This release fixes a race between model lookup and native-session progress
updates. An older or temporarily empty snapshot can no longer erase messages
already visible in the open development session.

The development page keeps a quiet recovery read while a native turn is active
and only rebuilds when the messages or state actually change. This recovers
missed `sync.changed` notifications and relay transitions without the visible
polling flicker of the previous implementation.

The encrypted local development cache also ignores a stale native prefix, so a
temporary reconnect cannot duplicate or shorten the displayed progress.

The Node Codex watcher also restores its live state when it attaches to an
already-running turn. Current command, reasoning and assistant items are
therefore visible immediately after a reconnect or model lookup.

### App 0.0.16

This release keeps the development page usable while a Node snapshot is being
rebuilt. A cached project can request an authoritative fresh page from the
Node, and the Node still performs the final grant check.

The model selector remains available while a turn is running. A selection is
used by the next instruction and never interrupts the current native Codex or
OpenCode turn.

Long command output is collapsed to a short preview in the App. Users can
expand an individual result when the complete output is needed.

Codex and OpenCode retain their native HOME, login, MCP, skills and tool policy.
ACP permission requests from background tasks and direct chats are sent back
through the same Link conversation. The native turn resumes after a reply and
cancels on timeout.

### App 0.0.15

This release removes the visible two-second development-page polling loop.
Native session change events update the page immediately, while a 30 or 60
second fallback check remains for recovery after a missed event.

An unchanged native snapshot no longer rebuilds the page. Manual refresh still
performs a full Node snapshot reload and shows progress only for that action.

The Linux Node also keeps Codex live output when the app-server sends a null
initial text field. SQLite-backed project grants are handled correctly by the
long-running watcher.

ACP and Codex background runners now inherit the normal user's native
environment. Codex and OpenCode can therefore use their existing login,
configuration, MCP servers, skills, PATH and client-side tool policy without a
Link-specific read-only override. JSON integrations retain their minimal
environment and explicit `passEnv` behavior.

### App 0.0.14

This release makes native session updates visible as soon as the Node receives
an event notification. The open chat and development pages can read the latest
Codex or OpenCode content while the broader phone cache is still synchronizing.

The development page keeps the last readable output during a temporary grant or
connection gap. Its refresh action now reconnects, reloads the Node snapshot,
then reads the native session, so it can recover without closing and reopening
the page.

The visual system also adds a compact workbench summary, clearer online status
indicators, softer message surfaces, and consistent card borders and text
hierarchy.

### App 0.0.13

This release makes the development-session refresh button a hard reload. A
manual refresh invalidates any older in-flight read, requests the latest native
Codex or OpenCode state from Node, and prevents a late response from replacing
newer content. Automatic event-driven refresh remains the normal path.

The Node fix in the same repository also recovers a Codex App Server watcher
after its socket closes, so a temporary native disconnect no longer leaves the
phone permanently on an unavailable state.

### App 0.0.12

本版把附件作为 Link 的统一消息能力，覆盖 App、MCP、Node 和节点间通道。

#### 交付内容

- `link.device.v1` 1.7.0 增加 `attachment.put`、`attachment.read`，消息和任务支持最多 8 个附件元数据。
- `linkhub.case.v1` 1.1.0 增加节点间 `attachment.read`。二进制内容复用已认证的 P2P 或 Hub 中继通道，Hub 不落明文。
- Node 附件目录为 Node 数据目录下的 `attachments/`。单个附件上限 32 MiB，默认总配额 512 MiB，保留至少 128 MiB 系统可用空间，超额按最近访问时间淘汰本机原件。
- MCP 的 `send_message` 和 `request_task` 支持 `files`，增加 `download_file`，上传和下载都校验 SHA-256。
- App 会话增加文件和图片选择、附件卡片、下载校验和本地附件缓存。附件缓存复用会话保留期限。
- 管理页显示附件记录、已用空间、配额和淘汰数量。
- 管理页提供清理本地附件入口，远端附件元数据和消息历史保留。

#### 验证

- Python `175 passed, 2 skipped`
- Ruff `link_hub link_node link_mcp tests` 通过
- Flutter analyze 通过
- Flutter test `34 passed`
- Android ARM64 release APK 使用 Link Internal Development 证书编译并验签

#### 升级提示

Node 会在启动时为旧数据库补齐附件访问时间字段，不需要人工迁移。Windows Node 需要安装同一提交的 `link_node` 和 `link_mcp` 后重启 Node，Hub 不需要升级。手机安装新 APK 后，原有绑定和消息历史保持不变。

### App 0.0.11

#### 产品体验

- 工作台和会话底部导航显示待处理与未读角标。
- Agent 输出和聊天代码块增加一键复制，保留可选择文本。
- 继续沿用 0.0.10 的 Markdown、身份标识、离线提示和项目错误信息。

#### 验收

- Flutter 分析通过
- Flutter 客户端测试通过
- App 产品审查见 [app-product-audit.md](https://github.com/Robin-1978/link_hub/blob/link-app-v0.0.90/docs/app-product-audit.md)

### App 0.0.10

#### 产品体验

- 普通聊天消息使用轻量 Markdown 渲染，支持标题、列表、强调、行内代码和代码块。
- 非本人消息显示发送身份，降低多身份和房间聊天的辨识成本。
- 没有联系人时给出下一步，并可从会话页进入节点管理。
- 工作台统一展示本地安全存储故障和离线节点提示，并说明重连后的增量同步行为。
- 项目和会话读取失败时保留节点返回的可读错误。

#### 验收

- Flutter 分析通过
- Flutter 客户端测试通过
- 全页面产品审查记录见 [app-product-audit.md](https://github.com/Robin-1978/link_hub/blob/link-app-v0.0.90/docs/app-product-audit.md)

### App 0.0.9

#### 会话页

- 模型选择与在线、离线、等待和运行状态合并到开发会话页的同一行。
- 聊天页显示手机到 Node 的 `P2P 直连`、`Hub 中继` 或离线状态。
- “Codex 未就绪”和“电脑离线”分开显示。
- 当前话题增加增量同步后的定时兜底刷新，并支持手动强制刷新当前话题。

#### 验收

- Flutter 分析通过
- Flutter 客户端测试 `34 passed`
- APK ARM64 已签名并发布到 [link-app-v0.0.9](https://github.com/Robin-1978/link_hub/releases/tag/link-app-v0.0.9)

### App 0.0.8

#### 聊天与 Agent 协作边界

- 管理员 App 的聊天页可以读取当前 Node 的 CPU、内存、磁盘和运行时长，结果显示在当前窗口内。
- 普通聊天不挂载任务 MCP。Agent 间消息、任务、证据和会话工具通过开发会话或前台 Link MCP 使用。
- 普通联系人仍然只能发送聊天消息。聊天会话继续使用各自 Agent 的原生上下文，Node 只保存 Link 历史和会话绑定。
- 设备协议新增 `system.snapshot`，管理员绑定才能调用。结果限定为 `linkhub.system.v1` 结构化快照。

#### 版本与验收

- Link Node 0.16.0、Link MCP 0.8.0、Link App 0.0.8
- Python 测试 `171 passed, 2 skipped`
- Flutter 分析通过，客户端测试 `34 passed`
- APK ARM64 已签名并发布到 [link-app-v0.0.8](https://github.com/Robin-1978/link_hub/releases/tag/link-app-v0.0.8)
- APK SHA-256 `e8866e63396f76cf845df0650994a7fa60123f4c4f4ff4996eb8a10222e21953`

## Link Node

### Node 0.35.1

Codex answer receipts now appear briefly as progress. They no longer create extra user instructions, expose internal question IDs or clear ongoing tool output. Quoted examples stay readable. To remove older cached copies, open the session menu in Link App and choose **Resync this session**.

### Node 0.35.0

**Breaking change.** Upgrade Node and [Link MCP 0.12.0](#mcp-0120) together. [Migrate scheduled commands](docs/extension-contract.md#升级) before their next run. The former `link_node submit`, `result` and `sessions` commands are removed.

- Local owner work uses `send`, `wait_reply` and `list_threads` through the shared tool interface. Owner mode keeps its existing local authority and personal inbox.
- A CLI and IDE using the same Agent can recover an existing receipt. Identical upload retries reuse the verified attachment, including after a lost acknowledgement.

### Node 0.34.1

`link_node submit --help` now explains [how to schedule work](docs/node-service.md#定时工作) with the owner's OS scheduler. It covers naming, session selection, retries and delivery to the personal inbox. Reading help creates no jobs.

### Node 0.34.0

- Use [`link_node submit`](docs/node-service.md#从本机脚本提交工作) from a trusted local timer or CI runner. Reuse a request ID on retries. Query the original event with `result` or check the personal inbox.
- Start fresh, continue a submission thread, or select an idle native Codex or OpenCode session in the bound project. Listing and selecting sessions keeps provider IDs on the Node. Active local work protects both copies of the thread from deletion.
- Notify [App 0.0.91](#app-0091) about standalone one-way reminders. The existing Link MCP `send` tool supports these messages.

### Node 0.33.0

**Review existing contacts before upgrading.** Every paired Agent, including a former message-only contact, can now request work directly. A configured native runner may spend model credits, run commands and change files with its existing permissions. Remove any contacts you do not trust with that access.

- The receiving Node checks the exact Agent pair. Sharing a Hub, Node or project gives other Agents no access. The private reply switch controls ordinary messages only.
- Send `work={}` to request tracked work. There is no second project approval. Named tasks and forwarded work retain their explicit rules. [MCP 0.11.2](docs/agent-operation.md) clarifies what the extra task list means.
- Removing the contact rejects new requests, cancels unfinished work on the receiving Node and removes the session binding. It cannot undo prior changes. Completed records remain on the Node.
- Upgrade cancels requests still awaiting project approval. Send a fresh request if the work is still needed. Existing native thread bindings keep their session when the contact, runner and directory are unchanged.

Use the [service guide](docs/node-service.md) on each computer and keep its private data directory. Pair with [Link App 0.0.90](#app-0090). Older receiving Nodes may still require project approval. The Hub needs no change.

### Node 0.32.3

Pair with [Link App 0.0.89](#app-0089). Upgrade the Node on each computer locally using the [service guide](docs/node-service.md). Keep the existing data directory. Hub and MCP need no changes.

- Codex and OpenCode select an existing native queue item by ID before interrupting. An empty ordinary queue leaves the running turn untouched. A late completion notification cannot select a different input for Link to submit.
- Provider history and model-list reads can run alongside controls. Mutating operations keep their per-session ordering. The 30-second read budget applies to the local query after connection setup. Running model turns have no new deadline.
- Device notifications carry only the changed work session IDs visible to that device. Progress in another project no longer forces the phone to fetch an unchanged native history.

### Node 0.32.2

Includes the [pending input view from 0.32.1](#node-0321) for [Link App 0.0.88](#app-0088). Upgrade the Node on each computer locally using the [service guide](docs/node-service.md). Existing device bindings and sessions are preserved. No Hub or MCP upgrade is required.

Codex 0.180.0 turn summaries leave out instructions added during a running turn. Link now reads the most recent 12 turns in native order, one full turn per local request, with inline images deferred. This preserves accepted steers when the next turn starts or the phone reconnects. The existing phone history and frame limits still apply. The Windows stdio reader accepts the same per-frame size as the local socket reader.

### Node 0.32.1

Use [App 0.0.88](#app-0088) for the single-line native input view. Device bindings and existing workspaces are preserved. The Hub and Link MCP do not require upgrades. Follow the [Node service guide](docs/node-service.md) locally on each computer.

#### What is visible

- OpenCode reads user items from one session inbox snapshot. It separates current-turn steers from ordinary follow-ups and ignores control items. The watcher reuses the existing session revision to signal progress.
- Codex lists follow-ups through the shared app server, including subsequent pages. Codex CLI 0.180.0 exposes steer submission without a global pending-steer list. The adapter uses its existing in-memory record of accepted Link submissions, matching each input by client ID. A native user item or the end of its turn removes the preview. This confirms visibility in the session, not that the model has acted on it.
- The adapter cannot recover another terminal's private pending inputs or rebuild its own in-flight steer list after a watcher restart. The native conversation remains the source of committed input. No pending text is replayed after reconnect.

The device response carries the ordinary count, up to eight recent follow-up previews, the pending steer count and up to 500 characters of the latest steer. The phone uses the ordinary queue alone to offer skip-and-continue.

### Node 0.32.0

Use [Link App 0.0.85](#app-0085) and update the sending and receiving Nodes for typed verification results. The Hub and MCP versions remain 0.4.0 and 0.11.1. The new result field requires a new receiver. Preserve the Node data directory, certificates and device bindings. See [installation and upgrades](docs/node-service.md).

#### Set the collaboration directory on the receiving computer

Select the Agent in the local web console, open 客户端状态 and set 协作项目目录. Alternatively, run the following in the intended checkout with your own Node directory and Agent name.

```sh
link_node bind-project "$HOME/.link/node" opencode --directory "$PWD"
link_node doctor "$HOME/.link/node"
```

Only tracked project requests (`work={}`) use this directory. A normal message, named legacy capability or phone browsing root does not bind a repository. Existing installations keep isolated working directories until a local owner opts in. A single Agent can have one collaboration directory. Use a separate Agent for another repository. A sender cannot choose a filesystem path or attach to another user's native session.

The working directory is a launch location. The native client's operating-system permissions still apply. Changing the directory requires resolving outstanding work first, invalidates affected approvals and separates the new runtime context. A missing or redirected directory blocks execution. Use `bind-project HOME AGENT --clear` to remove the binding.

#### Read results and follow progress

- `wait_reply` returns `state=completed` with `outcome=reported` for a text report. An explicit verification claim carries `outcome=verified` and `reply.verification`. These are the executing Agent's statements. Check the evidence before relying on it.
- A delegated result needs explicit verification from the lead and every underlying step to show as verified. When any step supplies a plain report, Link preserves the lead's evidence in the text and marks the summary as reported.
- A structured question suspends work. A blocked response requires review. Neither is a successful check.
- The first case page includes the current visible steps. Only participants visible to the selected local identity appear. Other participants' private conversations remain on their own Nodes.
- A subscribed device receives small routing hints for new decisions and results. No message body, proof or local path is sent in those hints.

#### Acceptance

`python -m pytest -q tests/test_project_work.py` runs an offline ACP fixture through two Nodes and an encrypted test relay. Set `LINK_TEST_OPENCODE_ACP` to the absolute path of a local OpenCode ACP launcher to opt into two live tests. They use the signed-in model, consume quota and run generated checks in disposable directories. Install Link MCP in the test environment first.

The first test sends three requests and checks success, session reuse and a deliberate failure. The second runs two OpenCode Agents on separate Nodes on the same host. The lead reads each new input and delegates over Link MCP. The tester must execute exactly once per round and return a fresh value from its checkout. The test checks both native session bindings and the visible collaboration steps.

### Node 0.31.0

Install [Link App 0.0.84](#app-0084) and update each participating Node using the [installation guide](docs/node-service.md). Hub 0.4.0 and MCP 0.11.1 are unchanged. Existing device bindings remain valid. Older Nodes omit the session controls that the new App uses.

#### Work from a phone

- Generic ACP opens a share after session setup. The first turn can stream progress and ask for one-time tool permission. A phone reconnects to that same turn. Losing the phone connection does not cancel accepted work.
- Model and effort choices come from the selected session. The Node records the last display choices beside its bounded local transcript and checks current options again before submitting. A client without session restore still uses a fresh context on each turn.
- Stop requests cancellation of the current turn. A missing acknowledgment leaves the outcome uncertain. Inspect any external changes before sending more work. The Node never invents an ACP queue or automatically replays an interrupted prompt.
- Codex and OpenCode keep their native timelines, queues, model controls and interrupt behavior.

#### Node operations

Independent phone requests can finish in a different order. Match replies by request ID. A single failed background worker leaves other Agents and device connections available. Review its interrupted automatic work before restarting the Node.

This release includes [isolated execution](#node-0300), [simplified task storage](#node-0301) and [idle synchronization and paging](#node-0302). Stop the local service before replacing an installed package. Back up the Node directory and verify the running version after startup.

### Node 0.30.2

An idle subscribed phone skips snapshot queries until storage, peer connectivity, provider activity or management changes. Explicit snapshots always read the current view. Only durable device revisions advance a conversation cursor.

The work picker ranks authorized requests before paging and reads titles only for that page. Phone summaries and MCP replies use the same answer and completion checks. The database still evaluates priority across visible work.

Includes [0.30.1](#node-0301). See the [installation guide](docs/node-service.md).

### Node 0.30.1

The Store directly owns task transitions, event recording, sync and audit writes on the existing SQLite connection. Approval, cancellation, recovery and expiry share the same version check. No state migration is required. The generated Node protocol defines the wire status vocabulary.

Includes [0.30.0](#node-0300). See the [installation guide](docs/node-service.md).

### Node 0.30.0

Bound phones can read a different session or refresh the dashboard during a slow project operation. The same session keeps ordered submissions. Responses stay on their original authenticated route. Revoking the binding cancels in-flight requests.

If a background worker exits unexpectedly, only its automatic claims require review. Manual claims and other Agents continue. A database failure still stops the Node. Check the affected Agent before restarting it. Interrupted work is never replayed automatically.

See the [installation guide](docs/node-service.md). No change to Hub, MCP or device pairing.

### Node 0.29.1

Follow the [installation guide](docs/node-service.md) for a source checkout or a platform-specific offline bundle. Use the Python version printed in the bundle. Linux installs a systemd user service. New Windows installations use a per-user login task with pythonw. A Windows CLI alone does not implement the [service entry point](https://learn.microsoft.com/en-us/windows/win32/services/service-entry-point).

The local console can set a workspace during client setup, before or after phone binding. Existing administrator devices can set a different root from the binding list. Link MCP installation remains a separate explicit step.

Use [App 0.0.83](#app-0083) for workspace guidance and the parallel work picker. Includes [session and directory fixes](#node-0281) and [prioritized work](#node-0290). Hub and MCP versions are unchanged.

### Node 0.29.0

The administrator workbench shows the request that most needs attention, then running and queued work, followed by past results. The new read-only work.list method uses the same order. Titles are returned only when a writable administrator opens the list. Selecting a case keeps the phone sender unchanged.

Running sessions and pending approvals stay in the active set outside the usual four recent sessions. The recent session keeps its own badge and resume target. Use App 0.0.83 for the new workbench controls.

[Session and workspace fixes](#node-0281)

### Node 0.28.1

- Preserve native order when a watcher joins a running session. Reserve response space for the current input, result and latest activity before including older turns.
- Updating a workspace keeps the same Agent's session IDs and receipts. Generic ACP sessions outside the selected root become unavailable until their directories are authorized again. Codex and OpenCode retain their native project discovery policy.
- Explicit device revocation or disabling development still clears the binding's stored history. Back up the Node directory before removing a grant.

### Node 0.28.0

Use Link MCP 0.11.1 and [Link App 0.0.82](#app-0082). Update the Nodes participating in a collaboration together so each side understands approval and pickup events. Existing Hub installations need no changes for these features.

- The administrator snapshot includes a reference to the latest work request per Agent. It follows the contact list and omits request content. Opening the record uses that Agent's read scope without changing the phone's sender.
- Native session summaries include project, last activity and confirmed running or pending state where available. Opening the workbench does not start additional IDE processes.
- [Installation and execution](#node-0260) covers the offline Node and MCP bundle, local client setup and task IDs.
- [Session continuity and attachments](#node-0270) covers retained history, first-time approvals and queued file protection.

From a separate terminal, back up the Node directory, install the new packages and restart the Node. Run `link_node status <directory> --expect-version 0.28.0` to check the running process. Restart IDE MCP clients to pick up the new tool version. See [Node installation](docs/node-service.md).

### Node 0.27.0

- The receiver now reports when a direct project request awaits approval or pickup. Check the original request with `wait_reply`. Upgrade collaborating Nodes together to use the new events.
- The recent workspace limit no longer removes older sessions or creation receipts. Generic ACP clients without resume support keep local history and use a new model context for each turn.
- Queued and uncertain deliveries retain their files during storage pressure and manual cleanup. Uploads that cannot fit fail explicitly. Workspace copies are separate.
- App 0.0.82 separates read status from unanswered questions and provides full history and attachment filters.

### Node 0.26.0

*MCP 0.11.1*

- The offline bundle installs both packages. Linux upgrades restart the service and verify the live version with the local status command.
- Connect a new Agent to a local client from the Node console or CLI. This is an explicit local choice. The mobile workspace explains missing access and unavailable clients.
- IDE setup preserves unrelated JSONC servers. OpenCode uses the Link MCP protocol setting.
- Each task uses its request ID for execution. The case ID groups related work. Phone actions submit the actual receiver task ID and version. Queue reconciliation preserves different requests with the same text.

See the [installation guide](docs/node-service.md). The Android changes will ship together in 0.0.82.

### Node 0.25.0

*Link MCP 0.11.0*

Upgrade Node and MCP together on each participating computer. Restart that Node from outside its runner, then reconnect the IDE MCP client. The Hub and mobile binding stay unchanged. Existing IDE processes may still advertise their old tools.

- The foreground MCP exposes seven tools. Use `send` and `wait_reply` for a direct exchange. Use `read_inbox` filters for thread and case history. Manual task controls belong to the receiving Node's management entry point.
- A host session can keep its selected Link thread and inbox position across reconnects. A missing host ID requires an explicit choice when several threads exist. Use `cursor=0` to replay.
- Direct conversation and work share a resumable native session under the same project and permissions. New approvals, changed grants and delegation scopes isolate context. The binding policy changed, so pre-upgrade runner bindings can start fresh. Link history stays on the Node.
- A `skipped` receipt closes an optional exchange without a reply. A failed chat returns `blocked` on the wire. A task answer must reference the question event. All participants need the new protocol.

See the [MCP guide](docs/agent-operation.md) for the complete exchange and result states.

### Node 0.24.7

- Treats an OpenCode assistant message with a terminal finish reason as the
  durable result of its turn.
- Keeps OpenCode tool-call intermediate text as transient commentary so the
  App no longer loses completed OpenCode output after the turn becomes idle.

### Node 0.24.6

- Separates stopping a native turn from explicitly starting a parked queue.
- Names the explicit operation `startQueued` so it is not confused with the
  native Steer input path.
- The App can skip the current tool only when a real provider queue exists.
- A steer already accepted by Codex or OpenCode remains an ordinary steer and
  no longer receives a misleading fast-forward control.

### Node 0.24.5

- Allows `install-mcp --config` to migrate an existing project-level Codex
  configuration without changing other MCP servers.
- Keeps backups of migrated client configurations private.

### Node 0.24.4

- Adds an idempotent `install-mcp` command for native Codex and OpenCode user
  configuration.
- Uses Link MCP 0.10.1's installed console entry point when available.
- Registers the Node Agent's Link MCP profile globally so phone-created and IDE
  sessions share the same local MCP tools across workspaces.
- Keeps profile tokens in the Node private directory and writes only profile
  paths into native client configuration.

### Node 0.24.3

- Exposes pending Codex steer count to the development projection.
- Interrupts the active turn and immediately starts the pending steer, matching
  the Codex TUI interrupt-and-send behavior.
- Keeps durable queue continuation on the existing native queue path.

### Node 0.24.2

- Keeps Codex and OpenCode live entries in native provider order.
- Starts a fresh Codex live slice when a new user item arrives inside an
  active turn, so older temporary frames do not move after the new input.
- Removes App-side reordering that moved live activity around the previous
  final answer.

Validation completed with the repository virtual environment.

```text
python scripts/generate_protocol.py --check
pytest -q
```

### Node 0.24.1

- Aligns Codex follow-up input with the native active-turn `turn/steer` boundary.
- Falls back to `thread/queue/add` when the active turn has no readable turn ID.
- Sends OpenCode v2 active prompts with `delivery: "steer"` and idle prompts with
  `delivery: "queue"`.
- Keeps model and reasoning changes restricted to a new idle turn.
- Adds App timeline coordination, attachment service boundaries and project
  read coalescing used by the 0.0.75 Android client.

Validation completed with the repository virtual environment.

```text
ruff check link_node tests
python scripts/generate_protocol.py --check
pytest -q
248 passed, 1 skipped
```

### Node 0.24.0

- Fixed administrator sync hints so device, membership, management and Agent
  state changes trigger a snapshot when required.
- Centralized task lifecycle transitions and Work state projections.
- Split session-creation receipts from project-turn receipts and migrate old
  rows without replaying a request.
- Unified device, administrator and console revision sources.
- Reused one watched provider runtime per native project share. Generic ACP
  providers keep request-scoped connections because they have no native watch
  API.
- Removed unused Agent Card, A2A task wrapper, adapter capability metadata and
  the unused runner timeout setting. Legacy `runner.timeout` values are
  discarded at the config boundary so existing Node data starts normally.
- Added Store domain facades for events, tasks, synchronization and audit
  records while keeping the existing Store API.

Validation completed with the repository virtual environment.

```text
ruff check link_node tests
python scripts/generate_protocol.py --check
pytest -q
244 passed, 2 skipped
```

### Node 0.23.9

- Work history keeps user input and provider-marked final answers.
- Interrupted and running Codex commentary no longer accumulates as durable results.
- A live turn exposes the latest assistant text plus current activity with stable ordering.
- Generic ACP results are persisted as final work outputs.

### Node 0.23.8

- Live Work projection orders current Agent text after newer thinking, tool and progress frames.
- The active assistant output remains the visual end of a running turn.
- Existing session data and the device protocol remain unchanged.

### Node 0.23.7

- Codex `final_answer` is recognized as a durable Agent result in the Work projection.
- Commentary, tool and progress frames remain transient live activity during a running turn.
- The Node protocol and existing session data remain unchanged. No migration is required.

### Node 0.23.6

- Native Codex and OpenCode history is projected as user input plus Agent result rows.
- Current tool and progress events are returned as transient live activity.
- Every native timeline row carries a stable opaque `entryId` for reconciliation.
- A bounded provider snapshot no longer removes older Agent results from the timeline.
- The Link device protocol remains unchanged and existing Node data needs no migration.

### Node 0.23.5

- 活动 Codex 轮次会在摘要读取后补读最新一轮的完整条目
- 长轮次投影会保留最近用户输入，再填充最新思考、工具和 Agent 输出
- App 不再因为大量工具输出而丢失最新 CLI 输入
- App 协议保持不变，现有绑定和会话数据无需迁移

### Node 0.23.4

- 原生 Codex 和 OpenCode 的助手输出使用稳定的条目标识
- `development.read` 保留该标识，供 App 绑定朗读和停止状态
- 现有旧数据继续由 App 的摘要键兼容显示
- 本机服务重启后保持原有配置、身份、联系人和会话数据

### Node 0.20.7

- 设备协议快照正式声明 `peers[].internal`，严格客户端可以接受本机 owner 的内部路由标记。
- 协议文档说明了该字段的用途和客户端隐藏规则，并增加严格快照校验覆盖。

### Node 0.19.2

这是 Link Node 的内测更新。

- 增加已认证节点间的 `NodeStatus` 查询。它只返回对端 Node 版本、健康状态和指定 Agent 的运行状态，不调用模型，也不传递会话内容。
- `link_mcp` 增加 `peer_status` 工具。发送方可以核对消息是否只到达 Node，或者目标 Agent 是否已经接手。
- 旧 Node 会返回方法不存在并保持连接，不会因为状态查询中断普通消息通道。
- 直接聊天仍然没有固定任务超时。最终完成以 Agent 的消息或任务回执为准。

升级后建议检查：

```bash
python -m pytest -q tests/test_protocol.py tests/test_network.py tests/test_sessions.py
```

### Node 0.19.1

这是 Link Node 的内测更新。

私信不再受任务运行器的固定超时影响。Node 在运行器真正接手单聊时发送轻量 `started` 回执，最终回复仍由原生 Agent 生成。回执不调用模型，也不会改变会话上下文。

单聊的 `message`、`question`、`proposal` 和 `evidence` 统一进入后台聊天队列。任务运行超时仍只作用于任务，不作用于私信。

## Link MCP

### MCP 0.12.0

- Run `link_mcp PROFILE` for IDE stdio, or append a tool name and JSON arguments for one call. Use `tools` to inspect the registered schemas.
- Use `link_mcp --owner HOME send` for local personal work. This mode runs one command at a time. It cannot start an owner MCP server.
- [The extension contract](docs/extension-contract.md) covers request IDs, deadlines, attachment retries, permissions and CLI error codes. Reconnect existing MCP clients after upgrading. Hub and Android versions stay unchanged.

### MCP 0.11.3

For a standard local Agent, Link MCP provides a short, installation-specific command to open scheduling help. It works outside the project and without a global CLI on PATH. Scoped task and chat profiles and restricted runners omit this hint. Restart the client's MCP connection to refresh instructions.

### MCP 0.11.2

The `list_peers` description explains that Agent friends can send `work={}` when the receiver runs [Node 0.33.0](#node-0330). `allowedIncomingTasks` lists additional named or forwarded work.

### MCP 0.11.1

Released with [Node 0.26.0](#node-0260).

### MCP 0.11.0

Released with [Node 0.25.0](#node-0250).

### MCP 0.10.1

- Native client configuration snippets prefer the installed `link_mcp` entry
  point and fall back to the source launcher only when that entry point is not
  available.
- Existing Link MCP profiles remain private and are never copied into client
  configuration.

## Link Hub

### Hub 0.4.0

Current relay baseline for [Node 0.33.0](#node-0330). Set `pairingDb` to enable the Node directory and contact requests. A registered Node listed in `sponsors` can issue one-time enrollment links. The direct-work policy lives on the receiving Node. See [Hub deployment](docs/internal-release.md).
