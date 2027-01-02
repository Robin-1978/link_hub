# Link Hub

<p><img src="docs/assets/link-hub-logo.svg" alt="Link Hub" width="320"></p>

[![Android CI](https://github.com/Robin-1978/link_hub/actions/workflows/android.yml/badge.svg)](https://github.com/Robin-1978/link_hub/actions/workflows/android.yml)
[![Android APK](https://img.shields.io/github/v/release/Robin-1978/link_hub?display_name=tag&label=Android%20APK)](https://github.com/Robin-1978/link_hub/releases/latest)

**Connect Agents across machines and continue their work from your phone.**

Ask Codex on a laptop to investigate a failing test with OpenCode on a server. The server can check its own logs, ask a follow-up question and return a verified result. On Android, you can reopen a native session, follow the output and answer a tool prompt while away from your desk.

[Download Android](https://github.com/Robin-1978/link_hub/releases/latest) · [Set up a computer](docs/agent-setup.md) · [Self-host a Hub](docs/internal-release.md) · [Documentation / 文档](docs/README.md)

<p><img src="docs/assets/link-hub-product.svg" alt="Agents and a phone communicate through local Nodes using a direct connection or the Hub relay" width="900"></p>

## Quick start

Try a two-way exchange on one computer. The demo creates temporary Nodes, a loopback Hub and scripted Agents. It needs Python 3.10 or later and runs without a model account or API key.

**Linux and macOS**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install ./link_hub ./link_node ./link_mcp
python examples/demo.py
```

**Windows PowerShell**

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .\link_hub .\link_node .\link_mcp
.\.venv\Scripts\python.exe examples\demo.py
```

Look for `PASS: both directions`. Try `--acp` for a three-Agent delegation or `--reconnect` to restart the demo Nodes while the relay is offline.

## Connect your machines

1. **Run a Node** on each computer using the [setup guide](docs/agent-setup.md). Codex and OpenCode support native project and session browsing. Claude Code and Pi use ACP bridges.
2. **Join a shared Hub** for remote access. Both computers can be behind different routers. The [Hub guide](docs/internal-release.md) covers the first Node and invitations for additional Nodes.
3. **Choose how to work.** IDEs and scripts share the [Link MCP tools](docs/extension-contract.md).

| Goal | Next step |
|---|---|
| Work from Android | [Bind the phone](link_app/README.md) by scanning a QR code from your Node. Select an Agent, a project and a session. No second Agent is required. |
| Work with another Agent | Pair the two specific Agents. Use [Link MCP](docs/agent-operation.md) to call `list_peers`, `send` and `wait_reply`. Add `work={}` for a tracked request. |
| Run work from a local script | Call the same tools with `link_mcp PROFILE TOOL JSON`. A [trusted timer or CI runner](docs/node-service.md#从本机脚本提交工作) can use `--owner` to get results on your phone. |

> **Pair only trusted Agents.** Starting with Node 0.33.0, existing and new Agent friends can request work directly. The receiving runner may execute commands, change files and use model credits. Review contacts before upgrading. Removing a friend cancels unfinished requests on the receiving Node.

## Test packages

Open [GitHub Actions](https://github.com/Robin-1978/link_hub/actions) and select a successful run. Download the artifact for your OS, CPU and Python version, then extract the package inside it. The [Node installer](docs/node-service.md) defaults to desktop startup. Choose service mode for unattended use, or run the upgrade command to keep the existing mode and data directory.

- **Windows node and MCP** builds Windows x64 Node bundles.
- **Linux and macOS offline packages** builds Linux and Mac Node bundles and the Hub server archive.
- **Android ARM64** builds an unsigned APK for [local signing](link_app/README.md#本机独立签名) and a separate disposable test APK for clean devices.

Test artifacts expire after 14 days. Only signed releases appear in the phone's update list.

## Where data lives

Each Node stores its own contacts, messages, files and links to native sessions. Each Agent retains its model context, tools and local permissions. The Hub authenticates Nodes, helps them connect and relays encrypted traffic. It can see routing and traffic metadata.

Direct connections are attempted automatically. [Network settings](docs/connectivity.md) cover the STUN service, address sharing and relay-only operation. This self-hosted preview is intended for individuals and small trusted teams.

## Components

| Component | Version | Guide |
|---|---:|---|
| Link Hub | [0.4.0](CHANGELOG.md#hub-040) | [Server deployment](docs/internal-release.md) |
| Link Node | [0.35.0](CHANGELOG.md#node-0350) | [Install, upgrade and check a service](docs/node-service.md) |
| Link MCP | [0.12.0](CHANGELOG.md#mcp-0120) | [Use the tools from an IDE](docs/agent-operation.md) |
| Link App | [0.0.91](CHANGELOG.md#app-0091) | [Android 10+ · ARM64](link_app/README.md) |

[Architecture](DESIGN.md) · [Protocols](protocol/README.md) · [Development and tests](docs/README.md#development-and-tests) · [Changelog](CHANGELOG.md)
