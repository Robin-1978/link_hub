# Link App 0.0.15

This release removes the visible two-second development-page polling loop.
Native session change events update the page immediately, while a 30 or 60
second fallback check remains for recovery after a missed event.

An unchanged native snapshot no longer rebuilds the page. Manual refresh still
performs a full Node snapshot reload and shows progress only for that action.

The Linux Node also keeps Codex live output when the app-server sends a null
initial text field. SQLite-backed project grants are handled correctly by the
long-running watcher.

ACP and Codex background runners now inherit the normal user's native
environment. Codex and OpenCode can therefore use their existing login,
configuration, MCP servers, skills, PATH and client-side tool policy without a
Link-specific read-only override. JSON integrations retain their minimal
environment and explicit `passEnv` behavior.
