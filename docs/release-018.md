# Link App 0.0.18

This release preserves live native output when a model lookup, reconnect or
partial snapshot returns an older text prefix. The page keeps the longer
streaming text and the encrypted local cache avoids re-adding stale slices.

The page performs a quiet recovery read during an active turn and only rebuilds
when the message or state actually changes, so missed notifications recover
without visible flicker.

The Node Codex watcher restores live state when it attaches to an already
running turn. Current command, reasoning and assistant items become visible
after a reconnect or model lookup. Direct ICE cleanup also cancels stale STUN
retry timers before closing a failed path.
