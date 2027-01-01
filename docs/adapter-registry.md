# Local Agent adapters

[Setup](agent-setup.md) · [System design](../DESIGN.md) · [MCP tools](agent-operation.md)

Link connects to a local client in two directions. The client calls Link MCP to reach its contacts. The Node uses a runner to execute incoming work and a project adapter to drive a session from the phone. Configure the directions you need.

## Client setup

| `setup --client` | Incoming work | Phone sessions |
|---|---|---|
| `codex` | Codex CLI | [Codex App Server](../link_node/codex_adapter.py) |
| `opencode` | `opencode acp` | [OpenCode local API](../link_node/opencode_adapter.py) |
| `claude` | `claude-agent-acp` | [Generic ACP](../link_node/project_adapters.py) |
| `pi` | `pi-acp` | [Generic ACP](../link_node/project_adapters.py) |

The [launcher registry](../link_node/adapters.py) also lists `codex-acp`, `cursor-agent acp` and `grok agent stdio` for explicit ACP configuration or probing. A launcher entry alone does not provide native project discovery or add an option to `setup`.

## Claude Code and Pi

Install and sign in to the underlying clients first. On a machine with Bash, Node.js and npm, the [bridge installer](../scripts/install-local-acp-adapters.sh) installs both bridges for the current user. By default their launchers live under `~/.local/bin`. The account running the Node must be able to find them.

```bash
bash scripts/install-local-acp-adapters.sh
link_node probe-acp claude
link_node probe-acp pi
```

The wrappers honor `CLAUDE_CODE_EXECUTABLE` and `PI_ACP_PI_COMMAND`. Use `probe-acp … --executable PATH` to select a bridge explicitly. The probe checks ACP initialization without sending a model prompt. Test a real session separately to verify login, model access, tools and quota.

## MCP in an IDE

Use `link_node install-mcp HOME AGENT --client codex` or `--client opencode` for user-level configuration. For manual setup, `link_mcp --config CLIENT PROFILE` prints a snippet for Codex, OpenCode, Claude Code or Cursor. Use an existing local `mcp-AGENT.json` profile. Keep the profile private. The [snippet generator](../link_mcp/adapters.py) references it by path.

## Session behavior

- Native adapters read the provider's project catalog, active session, queues and file changes. The [project registry](../link_node/project_registry.py) selects the implementation.
- Generic ACP clients stream progress and can request permission. Model and reasoning options depend on what the client advertises. Restoring an existing session requires `session/resume` or `session/load`. With `historyOnly=true`, the phone can display saved history and the next turn starts a fresh native context. If an existing native binding cannot be resumed, start a new session explicitly.
- Each receiving Node retains its own [session binding](../link_node/sessions.py). A phone workspace, a direct work directory and an IDE's MCP profile have distinct purposes.

[Adapter tests](../tests/test_adapters.py) · [Native project tests](../tests/test_projects.py) · [Session tests](../tests/test_sessions.py)
