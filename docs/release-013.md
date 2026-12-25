# Link App 0.0.13

This release makes the development-session refresh button a hard reload. A
manual refresh invalidates any older in-flight read, requests the latest native
Codex or OpenCode state from Node, and prevents a late response from replacing
newer content. Automatic event-driven refresh remains the normal path.

The Node fix in the same repository also recovers a Codex App Server watcher
after its socket closes, so a temporary native disconnect no longer leaves the
phone permanently on an unavailable state.
