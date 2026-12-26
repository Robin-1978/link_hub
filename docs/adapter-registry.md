# Local Agent Adapter Registry

Link Node uses one provider-neutral ACP client for local Agent processes. The
registry in `link_node/adapters.py` contains only launch metadata and a small
amount of capability metadata. It does not contain model credentials, user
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
| `cursor` | Cursor Agent | `cursor-agent acp` | None yet |
| `grok-build` | Grok Build | `grok agent stdio` | None yet |

The executable can be overridden for a local installation. Arguments after the
executable remain owned by the registry entry. Node never downloads or updates
these programs when a runner starts.

## Capability probing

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
