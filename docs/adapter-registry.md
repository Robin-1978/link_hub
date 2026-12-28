# Local Agent Adapter Registry

Link Node uses one provider-neutral ACP client for local Agent processes. The
registry in `link_node/adapters.py` contains launch metadata and declared
lifecycle capability metadata. It does not contain model credentials, user
permissions or provider conversation history.

## Generic and provider-specific code

`link_node/adapters.py` is generic. It starts an ACP process, performs the v1
handshake, sends prompts, receives streamed updates and forwards permission
requests.

`link_node/codex_adapter.py` and `link_node/opencode_adapter.py` are deliberately
provider-specific project adapters. They read each product's native project
catalog, session list, queue, model catalog and file-change events. These APIs
are not part of ACP, so putting them in the generic ACP transport would make
the common path fragile.

The boundary is therefore:

```text
Link protocol and runner lifecycle
        |
        +-- generic ACP adapter
        |       +-- Claude Agent ACP
        |       +-- Pi ACP
        |       +-- Cursor Agent ACP
        |       +-- Grok Build ACP
        |       +-- OpenCode ACP
        |       +-- Codex ACP
        |
        +-- native project projections
                +-- Codex App Server
                +-- OpenCode local API
```

## Registered ACP launchers

| Registry key | Label | Launch command | Native project projection |
|---|---|---|---|
| `codex` | Codex | `codex-acp` | Codex App Server |
| `opencode` | OpenCode | `opencode acp` | OpenCode local API |
| `claude` | Claude Code | `claude-agent-acp` | None yet |
| `pi` | Pi | `pi-acp` | None yet |
| `cursor` | Cursor Agent | `cursor-agent-acp` | Deferred |
| `grok-build` | Grok Build | `grok agent stdio` | None yet |

The executable can be overridden for a local installation. Arguments after the
executable remain owned by the registry entry. Node never downloads or updates
these programs when a runner starts.

## Local Claude Code and Pi setup

The repository includes `scripts/install-local-acp-adapters.sh` for a user-local
installation of the two ACP bridges. It places the bridge packages under
`$XDG_DATA_HOME/link-node` and creates `claude-agent-acp` and `pi-acp` launchers
under `$HOME/.local/bin`. It does not edit provider settings, credentials or a
running Node configuration.

The Claude bridge uses the installed Claude Code executable through
`CLAUDE_CODE_EXECUTABLE`. The current upstream bridge requires Claude Code
2.1.327 or newer when a session sends MCP servers or settings. A lower version
can still complete the ACP handshake, but those session features are not
guaranteed. Pi uses `PI_ACP_PI_COMMAND` and keeps Pi's normal model, extensions,
MCP servers and session directory.

Run the following checks after installation:

```bash
python -m link_node probe-acp claude
python -m link_node probe-acp pi
```

These commands validate only the ACP transport and session initialization. A
real prompt also needs the provider configured for the local CLI. A missing
model endpoint or an unavailable upstream is reported by that provider and
does not mean the ACP bridge failed.

## Capability probing

Each registry entry declares the ACP lifecycle vocabulary `probe`, `start`,
`emit`, `stream`, `resume` and `cancel`. Codex and OpenCode additionally
declare `inspect` because Link has native project projections for those two
providers. The declaration describes the adapter contract, not a promise from
a particular installed provider. A successful probe and the provider's
runtime capabilities decide which actions Node and App enable.
`adapter_descriptor()` exposes only this redacted metadata to Agent Cards.

`probe-acp` starts only the selected process, sends `initialize`, records the
declared protocol and authentication methods, then closes the process without a
prompt. A configured Agent is considered ready only after this probe and a
normal session test succeed.

The App should show model, reasoning effort, image, file, permission, resume
and diff controls only when the selected Agent advertises the corresponding
capability. Missing capability means unavailable for that Agent version. It
does not become a fake disabled control.

## Session boundary

Every Link session stores the native session identifier together with the Node,
Agent, provider and workspace. Native context remains owned by the provider.
When an adapter cannot resume a native session, Link starts a new session and
keeps that fact explicit in the UI.

## Failure isolation

Each Agent runs as its own child process. A failed adapter can be restarted by
the local Node supervisor without stopping other Agents or the Node service.
Changing an Adapter Registry entry is local configuration work. It never sends
an update or restart command to another Node.
