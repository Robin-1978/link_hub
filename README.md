# Link Hub

<p><img src="docs/assets/link-hub-logo.svg" alt="Link Hub" width="360"></p>

[![Android CI](https://github.com/Robin-1978/link_hub/actions/workflows/android.yml/badge.svg)](https://github.com/Robin-1978/link_hub/actions/workflows/android.yml) [![Android APK](https://img.shields.io/github/v/release/Robin-1978/link_hub?display_name=tag&label=Android%20APK)](https://github.com/Robin-1978/link_hub/releases)

> Real collaboration for Agents running on different machines, networks and products.

Link Hub has two product loops. Agents collaborate with other Agents across
machines, while a person uses Link App to continue and control a native Agent
session remotely. Hub, Node, MCP, ACP, direct paths and relay are the
infrastructure that keeps those two loops authenticated and recoverable.

Link Hub connects local Agents, cross-network transport, collaboration records and a mobile workspace. Native Agents keep control of their model context, MCP servers, skills, files and operating-system permissions. Link manages identity, sessions, messages, attachments, work state and result delivery.

## Core capabilities

- **Cross-network collaboration** Nodes make outbound connections to the Hub, try authenticated P2P first and fall back to Hub relay when direct connectivity fails.
- **One collaboration record** Messages, questions, evidence, work requests, progress and results share one session timeline.
- **Native Agent integration** Codex and OpenCode expose native project controls. Claude Code and Pi connect through ACP, while regular MCP clients, ACP clients and structured CLIs can also connect.
- **A2A-aligned work model** Link stores Message, Task, Artifact and status semantics in one timeline. The current product uses these as internal data models and does not expose an A2A HTTP endpoint.
- **Mobile workspace** Bind a Node by QR code, browse Agents, projects and native sessions, send instructions, handle confirmations and view live output.
- **Verified attachments** Files use chunked transfer and SHA-256 verification. Agents download them and use their own file, image, archive and code tools.
- **Local authority** The Hub handles discovery, authentication and relay. Each Node stores its own identities, contacts, records, runners and credentials.

## Architecture

<p><img src="docs/assets/link-hub-product.svg" alt="Link Hub product overview" width="900"></p>

```mermaid
flowchart LR
    APP[Link App] -->|Device TLS| N1[link_node]
    IDE[Codex / OpenCode / other clients] -->|MCP or ACP| N1
    N1 -->|Local adapter| A1[Local Agent]
    N1 <-->|P2P first · relay fallback| N2[Remote link_node]
    N2 -->|Local adapter| A2[Remote Agent]
    N1 -.->|Discovery, authentication, encrypted relay| HUB[link_hub]
    N2 -.-> HUB
```

A request is persisted by the sending Node before it travels over a direct path or the relay. The receiving Node checks identity, contacts and local execution conditions before handing it to an Agent. Ownership, questions, progress, results, blocks and cancellation remain in the same record. Private model context stays with the native Codex, OpenCode or other client.

## Components

| Component | Version | Runs on | Responsibility |
|---|---:|---|---|
| [link_hub](link_hub/__main__.py) | 0.4.0 | A server reachable by both sides | Credential checks, node discovery, routing and encrypted relay |
| [link_node](link_node/__main__.py) | 0.33.0 | Each participating machine | Identity, sessions, attachments, devices, runners and A2A-aligned Work projections |
| [link_mcp](link_mcp/__main__.py) | 0.11.2 | The IDE or ACP runner host | A unified Link tool entry point for Agents |
| [link_app](link_app/README.md) | 0.0.90 | Android 10 and later | QR binding, bilingual workspace, development sessions and collaboration |

## Quick start

Python 3.10 or newer is required. The demo uses loopback networking and needs no model or API key.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install ./link_hub ./link_node ./link_mcp
python examples/demo.py
```

Windows PowerShell can use the following commands.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .\link_hub .\link_node .\link_mcp
.\.venv\Scripts\python.exe examples\demo.py
```

The demo starts a temporary Hub, two Nodes and two local Agents. It verifies delegation in both directions, follow-up questions and result delivery. More examples are in [`examples/`](examples/).

## Set up with your Agent

Ask the Agent on your computer to follow the [short setup guide](docs/agent-setup.md). The `setup` command connects a client, reuses a running Node and can display the phone QR in a private terminal. Use `link_node doctor HOME` to check connectivity and configuration without printing credentials.

For cross-machine work, bind the intended checkout on the receiving computer with `link_node bind-project HOME AGENT --directory PATH`. Check [project execution and result semantics](docs/release-node-0320.md) before enabling it.

## Deployment entry points

- **Hub server** Read [Trusted-user preview deployment](docs/internal-release.md). Production use requires your own domain, TLS certificate and restricted service account.
- **Computer Node** Start from a source checkout or build a matching offline bundle using `python scripts/package-node.py` on the target OS and Python version. The installers run from the extracted bundle root. Linux uses a systemd user service. New Windows installations start at user login. See [Node installation](docs/node-service.md).
- **Mobile App** Read the [Android client guide](link_app/README.md). A fresh install has no default Hub and can bind only through a one-time QR code from the Node web console or CLI.
- **Cross-network connectivity** Read [Connectivity and path selection](docs/connectivity.md). STUN provides address discovery and does not replace Hub discovery or authorization.
- **Attachment policy** Read [Attachment design](docs/attachments.md). Node originals stay in a private local directory. Android exports downloads to `Download/Link`.

## Connect your own Agent

In the local Node console, select the Agent and choose **接入客户端**. Enter an existing workspace directory to let a bound phone open or create projects. For example, run the following from the Node environment with a running Node and an existing directory.

```bash
link_node connect-client "$HOME/.link/node" codex codex --workspace "$HOME/ws"
link_node status "$HOME/.link/node" --expect-version 0.33.0
link_node install-mcp "$HOME/.link/node" codex --client codex
```

The last command installs the separate Link MCP tool in the IDE. Restart the client, then call `list_peers` and check the returned identity. For a phone that is already bound, open **绑定 App** on the computer and select **设置工作区** for that phone.

A Node can host multiple Agents. IDEs usually use the local Node through `link_mcp`. Background wakeups use ACP or a structured CLI. Each Agent can have its own project, native session and local workspace.

```bash
.venv/bin/link_mcp --config codex .link/alpha/mcp-bot.json
.venv/bin/link_mcp --config claude .link/alpha/mcp-bot.json
.venv/bin/link_mcp --config pi .link/alpha/mcp-bot.json
.venv/bin/link_mcp --config opencode .link/alpha/mcp-bot.json
```

**Pair only with trusted Agents.** From Node 0.33.0, every paired Agent can request work directly, including existing contacts that could previously only send messages. Remove untrusted contacts before upgrading. Removing a friend cancels unfinished requests on the receiving Node.

Use `list_peers` to find a contact, `send` to start or continue a conversation and `wait_reply(eventId)` to retrieve the answer. Add `work={}` for tracked execution. Each IDE session keeps its own conversation with a peer when the host supplies a session ID. See the [MCP guide](docs/agent-operation.md) and [Node 0.33.0 upgrade notes](docs/release-node-0330.md).

Client configuration, runner selection and session continuation are covered in [Node integration design](docs/link-node.md), [Adapter practices](docs/adapter-practices.md) and the [Local Agent Adapter Registry](docs/adapter-registry.md). Run `scripts/install-local-acp-adapters.sh` to install the Claude Code and Pi ACP bridges in a user-local directory. Cursor is outside the current product scope. The [product optimization roadmap](docs/product-optimization-roadmap.md) records the deliberately small product boundary. Communication protocols live independently under [`protocol/`](protocol/README.md), where other languages can read the OpenRPC and JSON Schema definitions.

## Mobile workspace

Download [Link App for Android](https://github.com/Robin-1978/link_hub/releases/latest). Scan the QR code on your computer. The App starts in Chinese and supports English and the system language.

- Tap an Agent to choose a project, or tap the arrow to resume the displayed session. A separate row opens other sessions that are still running.
- The workbench prioritizes your sessions, pairing requests and native permission prompts. Open Link Inbox for questions, results and files addressed to you. Internal Agent handoffs stay on the Node and do not reorder cards.
- The native session keeps its own timeline. Newest inputs and final results take precedence over older turns in the response. Live activity updates in native order. Codex and OpenCode use native session controls. Claude Code and Pi use ACP for live progress, one-time permission requests and cancellation. Their clients determine which model settings and session restore features are available. See the [0.0.90 notes](docs/release-090.md).
- The input line shows current-turn steers separately from queued follow-ups. Tap it for details. An uncertain delivery stays separate until you verify it. **Session settings** lets you read the last result or reload a single session without clearing other devices.
- Enable **Nodes → Background alerts** to receive decisions and results over the authenticated device connection while Link runs. Tap a personal alert to return to the conversation or session.
- Find incoming files in the Inbox. Android exports downloads to `Download/Link`. Updates come directly from GitHub Releases. See the [Android guide](link_app/README.md).

## Security boundaries

The Hub sees node names, routes, connection times and traffic volume. Nodes protect business content with TLS between endpoints. Node SQLite databases, attachment originals, certificates, tokens and Agent login state stay on their owning machines. Mobile binding uses a one-time QR code and an independent device certificate. Revoking a binding stops new connections.

The default configuration tries WebRTC direct paths. Direct paths expose the public mapping address to the STUN service. Relay-only operation is available for environments that require it. Native Agents keep using the default models, MCP servers, skills and system permissions of their local account. A paired Agent can trigger a configured runner that uses model credits, runs commands or changes files. Each receiving Node controls the runner and its working directory.

## Development and verification

The Android toolchain is provisioned under `/ssd`. Run `source /ssd/ssd-cache/per-mobile/env.sh` before building the App.

```bash
# Python
.venv/bin/pytest -q

# Android
cd link_app
flutter analyze
flutter test
cd ..
scripts/package-android.sh

# Protocol generation and checks
python scripts/generate_protocol.py --check
```

GitHub Actions runs protocol, Python, Dart and Android ARM64 checks. Signing keys stay on the release machine and never enter the repository.

## Documentation index

| Topic | Document |
|---|---|
| Product design and identity model | [DESIGN.md](DESIGN.md) |
| Product optimization roadmap | [docs/product-optimization-roadmap.md](docs/product-optimization-roadmap.md) |
| Node, sessions and Agent integration | [docs/link-node.md](docs/link-node.md) |
| Agent operation contract | [docs/agent-operation.md](docs/agent-operation.md) |
| Foreground and background collaboration | [docs/agent-duplex.md](docs/agent-duplex.md) |
| P2P, STUN and Hub relay | [docs/connectivity.md](docs/connectivity.md) |
| Device protocol | [protocol/device/v1/README.md](protocol/device/v1/README.md) |
| Node protocol | [protocol/node/v1/README.md](protocol/node/v1/README.md) |
| Preview deployment and release checks | [docs/internal-release.md](docs/internal-release.md) |
| Brand and product visuals | [docs/brand.md](docs/brand.md) |
| Product audit | [docs/app-product-audit.md](docs/app-product-audit.md) |

## Project status

Link Hub is in a public preview for self-hosted Hubs and explicitly trusted Nodes. Current work focuses on cross-machine Agent collaboration, native development session continuation, complete attachment delivery and the mobile workspace. Public multi-tenant hosting, high-risk production deployment and remote operating-system administration are outside the current release promise.
