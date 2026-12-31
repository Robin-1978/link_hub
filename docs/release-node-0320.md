# Link Node 0.32.0

Use [Link App 0.0.85](release-085.md) and update the sending and receiving Nodes for typed verification results. The Hub and MCP versions remain 0.4.0 and 0.11.1. The new result field requires a new receiver. Preserve the Node data directory, certificates and device bindings. See [installation and upgrades](node-service.md).

## Set the collaboration directory on the receiving computer

Select the Agent in the local web console, open 客户端状态 and set 协作项目目录. Alternatively, run the following in the intended checkout with your own Node directory and Agent name.

```sh
link_node bind-project "$HOME/.link/node" opencode --directory "$PWD"
link_node doctor "$HOME/.link/node"
```

Only tracked project requests (`work={}`) use this directory. A normal message, named legacy capability or phone browsing root does not bind a repository. Existing installations keep isolated working directories until a local owner opts in. A single Agent can have one collaboration directory. Use a separate Agent for another repository. A sender cannot choose a filesystem path or attach to another user's native session.

The working directory is a launch location. The native client's operating-system permissions still apply. Changing the directory requires resolving outstanding work first, invalidates affected approvals and separates the new runtime context. A missing or redirected directory blocks execution. Use `bind-project HOME AGENT --clear` to remove the binding.

## Read results and follow progress

- `wait_reply` returns `state=completed` with `outcome=reported` for a text report. An explicit verification claim carries `outcome=verified` and `reply.verification`. These are the executing Agent's statements. Check the evidence before relying on it.
- A delegated result needs explicit verification from the lead and every underlying step to show as verified. When any step supplies a plain report, Link preserves the lead's evidence in the text and marks the summary as reported.
- A structured question suspends work. A blocked response requires review. Neither is a successful check.
- The first case page includes the current visible steps. Only participants visible to the selected local identity appear. Other participants' private conversations remain on their own Nodes.
- A subscribed device receives small routing hints for new decisions and results. No message body, proof or local path is sent in those hints.

## Acceptance

`python -m pytest -q tests/test_project_work.py` runs an offline ACP fixture through two Nodes and an encrypted test relay. Set `LINK_TEST_OPENCODE_ACP` to the absolute path of a local OpenCode ACP launcher to opt into two live tests. They use the signed-in model, consume quota and run generated checks in disposable directories. Install Link MCP in the test environment first.

The first test sends three requests and checks success, session reuse and a deliberate failure. The second runs two OpenCode Agents on separate Nodes on the same host. The lead reads each new input and delegates over Link MCP. The tester must execute exactly once per round and return a fresh value from its checkout. The test checks both native session bindings and the visible collaboration steps.
