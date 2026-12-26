# Link App 0.0.43

## Node 级手机绑定

- 手机绑定物理 Node，Node 管理员负责管理 Node 下的所有 Agent。
- `owner` 作为内部管理员身份保留，App 和 Node 网页不再把它显示成独立 Node 或 Agent。
- 同一个 Node 的多个旧设备凭据在 App 中归并显示，不再产生重复 Node 卡片。
- 管理页按 Node 聚合联系人，并在需要编辑时切换到对应 Agent。
- 新扫码流程只接受 Node 管理员二维码。
- 节点管理员绑定后自动获得已配置 Codex 和 OpenCode 的开发入口，不再额外开放 Agent 或开发项目。

## 验证

- Flutter analyze 通过，保留项目原有提示级 lint。
- Flutter tests 全部通过。
- Python tests 192 passed，2 skipped。
