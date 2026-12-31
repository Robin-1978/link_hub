# Connect an Agent to Link

Run in a local terminal on the computer that owns the Agent. Use a signed-in Codex, OpenCode, Pi or Claude Code client. Confirm which local Node and Agent the user intends to configure. Keep enrollment links, credentials, local console URLs and QR codes off chat and out of logs.

## From a checkout

Run once from the Link Hub source directory with Python 3.10 or later. For existing Nodes, use the installed Node executable and data directory. Keep the service running.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install ./link_node ./link_mcp
.venv/bin/link_node setup "$HOME/.link/node" studio --client opencode --workspace "$HOME/ws"
```

On Windows PowerShell the equivalent is

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .\link_node .\link_mcp
.\.venv\Scripts\link_node.exe setup "$HOME\.link\node" studio --client opencode --workspace "$HOME\ws"
```

Use an existing workspace directory. The default Agent name is the client name. Set `--agent NAME` to select an existing identity. Choose `--client codex`, `opencode`, `pi` or `claude`. Setup reuses an active Node or starts one in the foreground. Keep this terminal open. For persistent operation follow the [service guide](node-service.md).

## Optional actions

- Add `--join` for a private enrollment prompt when the Node has no Hub. The owner pastes the one-time link from a sponsor in the local terminal.
- Add `--bind-app` in the owner's private terminal after enrollment. The owner scans the QR and confirms the phone fingerprint. An existing administrator binding is preserved.
- Add `--project /absolute/checkout` only when the owner explicitly authorizes the target of incoming project work. A parent directory containing several repositories is a poor choice. Changing an existing target requires the separate local `bind-project` command.
- Add `--install-mcp` only when the owner requests a user-wide Link entry for Codex or OpenCode. Restart the client and verify `list_peers` shows the intended identity.

## Verify

Run `link_node doctor HOME`. Report the running version, Agent, Hub connectivity and remaining actions. `profile` indicates the local MCP profile file exists. `installed` and `launcher` check executable availability. Use an explicit model test to establish login, quota and provider readiness. If the Hub is offline, check its reachability. Keep an existing enrollment intact. Avoid asking a remote Agent to restart the Node that owns its current turn.
