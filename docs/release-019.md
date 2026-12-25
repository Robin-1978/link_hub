# Link App 0.0.19

The development conversation now shows an instruction immediately after the
Node accepts it. The native Codex or OpenCode snapshot remains authoritative
and replaces that optimistic row when it arrives, while stale snapshots cannot
remove it.

This closes the short gap where `queue/add` was acknowledged before the native
client exposed the user item in `thread/list`. The existing live watcher,
monotonic merge and quiet recovery read remain enabled.

The refresh button reads the selected native session directly. It no longer
waits for a full Node chat synchronization before showing development progress.
