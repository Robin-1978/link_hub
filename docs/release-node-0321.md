# Link Node 0.32.1

Use [App 0.0.88](release-088.md) for the single-line native input view. Device bindings and existing workspaces are preserved. The Hub and Link MCP do not require upgrades. Follow the [Node service guide](node-service.md) locally on each computer.

## What is visible

- OpenCode reads user items from one session inbox snapshot. It separates current-turn steers from ordinary follow-ups and ignores control items. The watcher reuses the existing session revision to signal progress.
- Codex lists follow-ups through the shared app server, including subsequent pages. Codex CLI 0.180.0 exposes steer submission without a global pending-steer list. The adapter uses its existing in-memory record of accepted Link submissions, matching each input by client ID. A native user item or the end of its turn removes the preview. This confirms visibility in the session, not that the model has acted on it.
- The adapter cannot recover another terminal's private pending inputs or rebuild its own in-flight steer list after a watcher restart. The native conversation remains the source of committed input. No pending text is replayed after reconnect.

The device response carries the ordinary count, up to eight recent follow-up previews, the pending steer count and up to 500 characters of the latest steer. The phone uses the ordinary queue alone to offer skip-and-continue.
