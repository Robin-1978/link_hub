# Link Node 0.24.4

- Adds an idempotent `install-mcp` command for native Codex and OpenCode user
  configuration.
- Registers the Node Agent's Link MCP profile globally so phone-created and IDE
  sessions share the same local MCP tools across workspaces.
- Keeps profile tokens in the Node private directory and writes only profile
  paths into native client configuration.
