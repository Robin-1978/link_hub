# Link Node 0.24.7

- Treats an OpenCode assistant message with a terminal finish reason as the
  durable result of its turn.
- Keeps OpenCode tool-call intermediate text as transient commentary so the
  App no longer loses completed OpenCode output after the turn becomes idle.
