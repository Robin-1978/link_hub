# Link Node 0.24.6

- Separates stopping a native turn from explicitly starting a parked queue.
- Names the explicit operation `startQueued` so it is not confused with the
  native Steer input path.
- The App can skip the current tool only when a real provider queue exists.
- A steer already accepted by Codex or OpenCode remains an ordinary steer and
  no longer receives a misleading fast-forward control.
