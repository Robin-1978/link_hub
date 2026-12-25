# Link App 0.0.15

This release removes the visible two-second development-page polling loop.
Native session change events update the page immediately, while a 30 or 60
second fallback check remains for recovery after a missed event.

An unchanged native snapshot no longer rebuilds the page. Manual refresh still
performs a full Node snapshot reload and shows progress only for that action.

The Linux Node also keeps Codex live output when the app-server sends a null
initial text field. SQLite-backed project grants are handled correctly by the
long-running watcher.
