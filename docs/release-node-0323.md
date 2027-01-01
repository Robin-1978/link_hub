# Link Node 0.32.3

Pair with [Link App 0.0.89](release-089.md). Upgrade the Node on each computer locally using the [service guide](node-service.md). Keep the existing data directory. Hub and MCP need no changes.

- Codex and OpenCode select an existing native queue item by ID before interrupting. An empty ordinary queue leaves the running turn untouched. A late completion notification cannot select a different input for Link to submit.
- Provider history and model-list reads can run alongside controls. Mutating operations keep their per-session ordering. The 30-second read budget applies to the local query after connection setup. Running model turns have no new deadline.
- Device notifications carry only the changed work session IDs visible to that device. Progress in another project no longer forces the phone to fetch an unchanged native history.
