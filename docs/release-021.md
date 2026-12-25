# Link App 0.0.21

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
