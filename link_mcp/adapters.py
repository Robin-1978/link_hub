"""Generate native client configuration without exposing the local profile token."""

import json
import shutil
import sys
from pathlib import Path

CLIENTS = ("codex", "claude", "cursor", "opencode")


def _command(profile):
    executable = shutil.which("link_mcp")
    if executable:
        return executable, [str(profile.resolve())]
    return str(Path(sys.executable).absolute()), [
        str(Path(__file__).resolve().with_name("__main__.py")),
        str(profile.resolve()),
    ]


def client_config(client, profile):
    # Only the profile's absolute path belongs in client configuration.
    command, args = _command(profile)
    if client == "codex":
        return (
            "[mcp_servers.link]\n"
            f"command = {json.dumps(command, ensure_ascii=False)}\n"
            f"args = {json.dumps(args, ensure_ascii=False)}"
        )
    server = {"command": command, "args": args}
    if client == "opencode":
        local = {
            "type": "local",
            "command": [command, *args],
            "protocol": "2026-07-28",
        }
        config = {"mcp": {"servers": {"link": local}}}
    elif client in {"claude", "cursor"}:
        if client == "claude":
            server["type"] = "stdio"
        config = {"mcpServers": {"link": server}}
    else:
        raise ValueError("unknown MCP client")
    return json.dumps(config, indent=2, ensure_ascii=False)
