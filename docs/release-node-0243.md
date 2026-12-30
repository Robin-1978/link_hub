# Link Node 0.24.3

- Exposes pending Codex steer count to the development projection.
- Interrupts the active turn and immediately starts the pending steer, matching
  the Codex TUI interrupt-and-send behavior.
- Keeps durable queue continuation on the existing native queue path.
