# Link App 0.0.17

This release fixes a race between model lookup and native-session progress
updates. An older or temporarily empty snapshot can no longer erase messages
already visible in the open development session.

The development page keeps a quiet recovery read while a native turn is active
and only rebuilds when the messages or state actually change. This recovers
missed `sync.changed` notifications and relay transitions without the visible
polling flicker of the previous implementation.

The encrypted local development cache also ignores a stale native prefix, so a
temporary reconnect cannot duplicate or shorten the displayed progress.

The Node Codex watcher also restores its live state when it attaches to an
already-running turn. Current command, reasoning and assistant items are
therefore visible immediately after a reconnect or model lookup.
