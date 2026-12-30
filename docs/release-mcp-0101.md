# Link MCP 0.10.1

- Native client configuration snippets prefer the installed `link_mcp` entry
  point and fall back to the source launcher only when that entry point is not
  available.
- Existing Link MCP profiles remain private and are never copied into client
  configuration.
