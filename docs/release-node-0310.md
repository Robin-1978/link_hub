# Link Node 0.31.0

Install [Link App 0.0.84](release-084.md) and update each participating Node using the [installation guide](node-service.md). Hub 0.4.0 and MCP 0.11.1 are unchanged. Existing device bindings remain valid. Older Nodes omit the session controls that the new App uses.

## Work from a phone

- Generic ACP opens a share after session setup. The first turn can stream progress and ask for one-time tool permission. A phone reconnects to that same turn. Losing the phone connection does not cancel accepted work.
- Model and effort choices come from the selected session. The Node records the last display choices beside its bounded local transcript and checks current options again before submitting. A client without session restore still uses a fresh context on each turn.
- Stop requests cancellation of the current turn. A missing acknowledgment leaves the outcome uncertain. Inspect any external changes before sending more work. The Node never invents an ACP queue or automatically replays an interrupted prompt.
- Codex and OpenCode keep their native timelines, queues, model controls and interrupt behavior.

## Node operations

Independent phone requests can finish in a different order. Match replies by request ID. A single failed background worker leaves other Agents and device connections available. Review its interrupted automatic work before restarting the Node.

This release includes [isolated execution](release-node-0300.md), [simplified task storage](release-node-0301.md) and [idle synchronization and paging](release-node-0302.md). Stop the local service before replacing an installed package. Back up the Node directory and verify the running version after startup.
