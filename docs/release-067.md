# Link App 0.0.67

本版包含：

- 工作台最终 Agent 结果卡片增加 Android 原生 TTS 朗读按钮
- 朗读默认关闭，用户点击后才播放，播放中可以停止
- 朗读自动去掉 Markdown 标记、代码块、Diff 和表格噪声
- 复制和朗读统一放在结果卡片底部操作区
- 通过 Android 标准 TextToSpeech 自动使用设备当前首选引擎，包括荣耀 AI 语音引擎

Android ARM64 包为 `link-app-2071-arm64-v8a.apk`，通过本机构建签名、ZIP 对齐和单证书校验。
