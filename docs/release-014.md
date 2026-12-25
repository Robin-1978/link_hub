# Link App 0.0.14

This release makes native session updates visible as soon as the Node receives
an event notification. The open chat and development pages can read the latest
Codex or OpenCode content while the broader phone cache is still synchronizing.

The development page keeps the last readable output during a temporary grant or
connection gap. Its refresh action now reconnects, reloads the Node snapshot,
then reads the native session, so it can recover without closing and reopening
the page.

The visual system also adds a compact workbench summary, clearer online status
indicators, softer message surfaces, and consistent card borders and text
hierarchy.
