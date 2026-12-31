# Link Node 0.25.0 and Link MCP 0.11.0

Upgrade Node and MCP together on each participating computer. Restart that Node from outside its runner, then reconnect the IDE MCP client. The Hub and mobile binding stay unchanged. Existing IDE processes may still advertise their old tools.

- The foreground MCP exposes seven tools. Use `send` and `wait_reply` for a direct exchange. Use `read_inbox` filters for thread and case history. Manual task controls belong to the receiving Node's management entry point.
- A host session can keep its selected Link thread and inbox position across reconnects. A missing host ID requires an explicit choice when several threads exist. Use `cursor=0` to replay.
- Direct conversation and work share a resumable native session under the same project and permissions. New approvals, changed grants and delegation scopes isolate context. The binding policy changed, so pre-upgrade runner bindings can start fresh. Link history stays on the Node.
- A `skipped` receipt closes an optional exchange without a reply. A failed chat returns `blocked` on the wire. A task answer must reference the question event. All participants need the new protocol.

See the [MCP guide](agent-operation.md) for the complete exchange and result states.
