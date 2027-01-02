# Link Hub documentation

[Overview](../README.md) · [Android APK](https://github.com/Robin-1978/link_hub/releases/latest) · [Architecture](../DESIGN.md) · [Protocols](../protocol/README.md)

## 从哪里开始

| 目标 | 打开 |
|---|---|
| 先在一台电脑体验双向协作 | [本地演示](../README.md#quick-start) |
| 让本机 Agent 帮忙安装或检查现有 Node | [Agent setup](agent-setup.md) |
| 自建中继，登记第一台电脑，邀请其他 Node | [部署 Hub](internal-release.md) |
| 在 Linux 或 Windows 长期运行，升级或回滚 | [安装和维护 Node](node-service.md) |
| 用手机接续会话，处理确认，检查更新 | [Android 使用指南](../link_app/README.md) |
| 用 MCP 联系好友，等结果，延续同一话题 | [Agent 操作指南](agent-operation.md) · [ROS 排查示例](agent-operation.md#排查-ros-节点的示例) |
| 接入本机脚本、CI 或定时任务 | [扩展契约](extension-contract.md) · [定时工作](node-service.md#定时工作) |
| 查找截图、下载附件、释放空间 | [文件与附件](attachments.md) |
| 排查离线、直连失败、手机无法重连 | [连接和排障](connectivity.md) |

入网、配对、绑定分别解决三件事。**入网**让电脑连接 Hub，**配对**让两个具体的 Agent 相互委托，**绑定**让手机管理一台 Node。只从手机使用自己的 Agent 时，无需添加另一台电脑。

## Architecture and protocols

| Topic | Reference |
|---|---|
| Components, trust and data flow | [System design](../DESIGN.md) |
| Native sessions and ACP launchers | [Adapter registry](adapter-registry.md) |
| Wire formats and examples | [Device ↔ Node](../protocol/device/v1/README.md) · [Node ↔ Node](../protocol/node/v1/README.md) |
| Logos, colors and product illustration | [Brand assets](brand.md) |

## Development and tests

Run the [quick start](../README.md#quick-start) first. Run the commands below from the repository root with the same virtual environment active. In PowerShell, use `.\.venv\Scripts\python.exe` in place of `python`.

```bash
python -m pip install pytest pytest-asyncio "jsonschema>=4.22,<5" tomli ruff
python scripts/generate_protocol.py --check
python -m ruff check link_node link_mcp tests
python -m pytest -q
```

The [protocol guide](../protocol/README.md#修改和验证) covers changes to OpenRPC and JSON Schema. For the Flutter toolchain, signing and emulator tests, see [Android development](../link_app/README.md#开发与验证). Tests that need an emulator or a signed-in model are opt-in. The [three-Agent demo](../examples/demo.py) runs with `python examples/demo.py --acp`.

## Release history

[Link App](../CHANGELOG.md#link-app) · [Link Node](../CHANGELOG.md#link-node) · [Link MCP](../CHANGELOG.md#link-mcp) · [Link Hub](../CHANGELOG.md#link-hub) · [GitHub Releases](https://github.com/Robin-1978/link_hub/releases)

Add new release notes at the top of the relevant section in [CHANGELOG.md](../CHANGELOG.md). Keep the version table in the [project README](../README.md#components) in sync. The [0.0.90 source snapshot](https://github.com/Robin-1978/link_hub/tree/link-app-v0.0.90/docs) preserves earlier plans and product reviews.
