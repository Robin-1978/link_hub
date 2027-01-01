# Link App 0.0.88

Android 10+ · ARM64 · versionCode 2092

- One line above the composer shows **Steer** for input to the current turn and **Queue** for follow-ups. Both counts can appear together. The preview shows the latest steer while one is pending, otherwise the last queued follow-up. Tap the line for detail.
- These indicators come from the connected Node. They disappear when the provider no longer reports pending input. An uncertain delivery remains a separate local notice. Viewing or dismissing a notice never submits work.
- A book icon opens the final answer for full-screen reading. Copy and speech stay attached to that response.

Use [Node 0.32.1](release-node-0321.md) on each computer for steer previews. Codex reports only steers acknowledged through the current Link connection. A separate CLI's local pending text can be invisible until Codex adds it to the conversation.
