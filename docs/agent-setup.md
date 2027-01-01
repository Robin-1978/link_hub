# Connect an Agent to Link

Run in a local terminal on the computer that owns the Agent. Use a signed-in Codex, OpenCode, Pi or Claude Code client. Confirm which local Node and Agent the user intends to configure. Keep enrollment links, credentials, local console URLs and QR codes off chat and out of logs.

Pair only trusted Agents. Node 0.33.0 lets all existing and new Agent contacts request direct work, including commands and file changes within the receiving runner’s permissions. Review contacts before upgrading.

For the first computer on a new Hub, use the [static enrollment instructions](internal-release.md#第一台-node). For Claude Code or Pi, check the [ACP launchers](adapter-registry.md#claude-code-and-pi) before setup.

## Choose the shortest path

| What you find | Next action |
|---|---|
| A running Node | Run its installed `link_node doctor HOME` with its actual data directory. Keep the service, existing devices and Agent names. |
| A stopped Node with existing data | Start the existing [service](node-service.md) and check it again. Avoid creating another identity. |
| No Node yet | Use a new, uncreated directory and the setup command below. Replace the example name and workspace with the local choices. |
| A local Node without a Hub | Use `link_node join-hub HOME` in the owner's terminal. An authorized sponsor can issue a one-time enrollment link with `link_node invite-node HOME`. |
| An online Node and a new phone | Run `link_node bind-app HOME` in the owner's private terminal. Scan the code from Link App and confirm the matching fingerprint on the computer. |

The Node enrollment link connects a computer to the Hub. The binding QR grants the phone administrative access to that Node. Pairing two Agents is optional and separate. The owner can open their own native sessions without pairing a second Agent or granting a collaboration directory.

## From a checkout

Run once from the Link Hub source directory with Python 3.10 or later. For existing Nodes, use the installed Node executable and data directory. Keep the service running.

For a new installation without a checkout, run `git clone https://github.com/Robin-1978/link_hub.git` in a suitable parent directory and enter `link_hub`. Keep this checkout separate from the project you want to control.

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

Use an existing workspace directory. The default Agent name is the client name. On an existing Node, supply the exact Node name and use `--agent NAME` to select an existing Agent. Create additional Agents from the local console before running setup. Choose `--client codex`, `opencode`, `pi` or `claude`. Setup reuses an active Node or starts one in the foreground. Keep this terminal open. For persistent operation follow the [service guide](node-service.md).

## Optional actions

- Add `--join` for a private enrollment prompt when the Node has no Hub. The owner pastes the one-time link from a sponsor in the local terminal.
- Add `--bind-app` in the owner's private terminal after enrollment. The owner scans the QR and confirms the phone fingerprint. An existing administrator binding is preserved.
- Add `--project /absolute/checkout` only when the owner explicitly authorizes the target of incoming project work. A parent directory containing several repositories is a poor choice. Changing an existing target requires the separate local `bind-project` command.
- Add `--install-mcp` only when the owner requests a user-wide Link entry for Codex or OpenCode. Restart the client and verify `list_peers` shows the intended identity.

## Verify

Run `link_node doctor HOME`. Report the running version, Agent, Hub connectivity and remaining actions. `profile` indicates the local MCP profile file exists. `installed` and `launcher` check executable availability. Use an explicit model test to establish login, quota and provider readiness. If the Hub is offline, check its reachability. Keep an existing enrollment intact. Avoid asking a remote Agent to restart the Node that owns its current turn.
