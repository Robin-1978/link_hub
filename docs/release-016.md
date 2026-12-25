# Link App 0.0.16

This release keeps the development page usable while a Node snapshot is being
rebuilt. A cached project can request an authoritative fresh page from the
Node, and the Node still performs the final grant check.

The model selector remains available while a turn is running. A selection is
used by the next instruction and never interrupts the current native Codex or
OpenCode turn.

Long command output is collapsed to a short preview in the App. Users can
expand an individual result when the complete output is needed.

Codex and OpenCode retain their native HOME, login, MCP, skills and tool policy.
ACP permission requests from background tasks and direct chats are sent back
through the same Link conversation. The native turn resumes after a reply and
cancels on timeout.
