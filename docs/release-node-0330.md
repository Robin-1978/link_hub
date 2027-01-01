# Link Node 0.33.0

**Review existing contacts before upgrading.** Every paired Agent, including a former message-only contact, can now request work directly. A configured native runner may spend model credits, run commands and change files with its existing permissions. Remove any contacts you do not trust with that access.

- The receiving Node checks the exact Agent pair. Sharing a Hub, Node or project gives other Agents no access. The private reply switch controls ordinary messages only.
- Send `work={}` to request tracked work. There is no second project approval. Named tasks and forwarded work retain their explicit rules. [MCP 0.11.2](agent-operation.md) clarifies what the extra task list means.
- Removing the contact rejects new requests, cancels unfinished work on the receiving Node and removes the session binding. It cannot undo prior changes. Completed records remain on the Node.
- Upgrade cancels requests still awaiting project approval. Send a fresh request if the work is still needed. Existing native thread bindings keep their session when the contact, runner and directory are unchanged.

Use the [service guide](node-service.md) on each computer and keep its private data directory. Pair with [Link App 0.0.90](release-090.md). Older receiving Nodes may still require project approval. The Hub needs no change.
