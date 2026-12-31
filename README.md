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
| [link_node](link_node/__main__.py) | 0.29.0 | Each participating machine | Identity, sessions, attachments, devices, runners and A2A-aligned Work projections |
| [link_mcp](link_mcp/__main__.py) | 0.11.1 | The IDE or ACP runner host | A unified Link tool entry point for Agents |
| [link_app](link_app/README.md) | 0.0.82 | Android 10 and later | QR binding, bilingual workspace, development sessions and collaboration |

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

## Deployment entry points

- **Hub server** Read [Trusted-user preview deployment](docs/internal-release.md). Production use requires your own domain, TLS certificate and restricted service account.
- **Computer Node** Read [Node service deployment](docs/node-service.md). Linux uses a user systemd service. Windows uses a detached scheduled task or service update so ACP cannot stop the Node that hosts it.
- **Mobile App** Read the [Android client guide](link_app/README.md). A fresh install has no default Hub and can bind only through a one-time QR code from the Node web console or CLI.
- **Cross-network connectivity** Read [Connectivity and path selection](docs/connectivity.md). STUN provides address discovery and does not replace Hub discovery or authorization.
- **Attachment policy** Read [Attachment design](docs/attachments.md). Node originals stay in a private local directory. Android exports downloads to `Download/Link`.

## Connect your own Agent

Creating an Agent gives it an identity. To enable a phone workspace, select the Agent in the local Node console and click **接入客户端**, or run `link_node connect-client <node-directory> <agent> codex`. Check the running release with `link_node status <node-directory>`. Use `install-mcp` for IDE tool access.

A Node can host multiple Agents. IDEs usually use the local Node through `link_mcp`. Background wakeups use ACP or a structured CLI. Each Agent can have its own project, native session and local workspace.

```bash
.venv/bin/link_mcp --config codex .link/alpha/mcp-bot.json
.venv/bin/link_mcp --config claude .link/alpha/mcp-bot.json
.venv/bin/link_mcp --config pi .link/alpha/mcp-bot.json
.venv/bin/link_mcp --config opencode .link/alpha/mcp-bot.json
```

Use `list_peers` to find a contact, `send` to start or continue a conversation and `wait_reply(eventId)` to retrieve the answer. Add `work={}` for tracked execution. Each IDE session keeps its own conversation with a peer when the host supplies a session ID. See the [MCP guide](docs/agent-operation.md) and [Node 0.29.0 upgrade notes](docs/release-node-0290.md).

Client configuration, runner selection and session continuation are covered in [Node integration design](docs/link-node.md), [Adapter practices](docs/adapter-practices.md) and the [Local Agent Adapter Registry](docs/adapter-registry.md). Run `scripts/install-local-acp-adapters.sh` to install the Claude Code and Pi ACP bridges in a user-local directory. Cursor is outside the current product scope. The [product optimization roadmap](docs/product-optimization-roadmap.md) records the deliberately small product boundary. Communication protocols live independently under [`protocol/`](protocol/README.md), where other languages can read the OpenRPC and JSON Schema definitions.

## Mobile workspace

The current public-preview APK is [`link-app-v0.0.82`](https://github.com/Robin-1978/link_hub/releases/tag/link-app-v0.0.82). The App keeps Chinese as the first-run language and provides English or system-following UI from Node settings. Agent-generated content remains in its original language. After binding, the mobile app lists authorized Agents grouped by physical Node. Tap an Agent card to choose a project and session, use the arrow to resume the session shown, or open the collaboration row to see the latest request and its outcome. Codex and OpenCode keep their native projections, while Claude Code, Pi and other registered ACP clients use the generic ACP work mode. File changes appear as compact cards with a dedicated Diff view. Screenshots and other attachments remain in the Inbox and ordinary Link conversations so the IDE timeline stays native. Node management keeps contacts available directly and folds device security and attachment maintenance into compact sections.

This iteration adds attachment upload progress, a conversation-only recovery read after a missed event, and a long-work budget for generic ACP session creation and turns. A busy ACP Agent is no longer reported as offline merely because its first turn takes longer than a short RPC window.

Attachment status appears inside the current message card. Android files are stored under `Internal storage / Download / Link`. Tapping again verifies and reuses the saved file instead of transferring it again. The App checks public GitHub Releases directly and does not route update traffic through the Hub or Node.

The 0.0.78 work page keeps terminal output previews to one compact line with an explicit expand action. Native history retains user inputs and provider-marked final results, while commentary, tool and progress frames remain transient live activity. Codex cache migration now removes stale tool, progress and compaction rows from the durable App timeline, keeping the current input adjacent to the live activity. Codex `final_answer` frames remain the completed result. App cache rows merge by stable entry identifiers, so a bounded native snapshot cannot erase older Agent output. Manual refresh reads the open conversation directly, and quiet recovery reads back off to 15 or 30 seconds because SSE is the normal update path. NodeSession now coalesces concurrent reads for the same native session and retries when a device event invalidates an in-flight response. Event-driven and recovery reads now supersede an older in-flight project read, while the manual refresh additionally re-syncs the Node snapshot. The model and reasoning controls remain available in the session settings menu without occupying a permanent second header row. A busy Codex session uses `turn/steer` so an App instruction joins the active turn at the next tool or result boundary. If no active turn ID is available, Link falls back to Codex's durable `thread/queue/add` queue. OpenCode uses the same distinction with `delivery: "steer"` for an active run and `delivery: "queue"` while idle. The App now renders provider activity in native order, clears a submission receipt once live progress is visible, and distinguishes a native session submission from an active-turn steer. Result playback controls use stable transcript identifiers, so a new result cannot move the Stop icon onto an older card. Work entries share one full-width workspace layout instead of chat-style left and right indentation.

## Security boundaries

The Hub sees node names, routes, connection times and traffic volume. Nodes protect business content with TLS between endpoints. Node SQLite databases, attachment originals, certificates, tokens and Agent login state stay on their owning machines. Mobile binding uses a one-time QR code and an independent device certificate. Revoking a binding stops new connections.

The default configuration tries WebRTC direct paths. Direct paths expose the public mapping address to the STUN service. Relay-only operation is available for environments that require it. Native Agents keep using the default models, MCP servers, skills and system permissions of their local account. Link does not turn remote text into operating-system commands automatically.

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
