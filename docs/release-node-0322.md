# Link Node 0.32.2

Includes the [pending input view from 0.32.1](release-node-0321.md) for [Link App 0.0.88](release-088.md). Upgrade the Node on each computer locally using the [service guide](node-service.md). Existing device bindings and sessions are preserved. No Hub or MCP upgrade is required.

Codex 0.180.0 turn summaries leave out instructions added during a running turn. Link now reads the most recent 12 turns in native order, one full turn per local request, with inline images deferred. This preserves accepted steers when the next turn starts or the phone reconnects. The existing phone history and frame limits still apply. The Windows stdio reader accepts the same per-frame size as the local socket reader.
