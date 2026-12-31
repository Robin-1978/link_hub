"""Generic ACP transport plus the local adapter registry.

Codex and OpenCode also have provider-specific project projections in
``codex_adapter.py`` and ``opencode_adapter.py``. Those files handle native
session listings, queues and diffs. This module stays provider-neutral and
only knows how to launch and speak ACP.
"""

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class AdapterSpec:
    """A launch recipe for one local Agent runtime."""

    name: str
    label: str
    command: tuple[str, ...]
    protocol: str = "acp"
    project_provider: str | None = None


ADAPTER_REGISTRY = {
    "codex": AdapterSpec(
        "codex",
        "Codex",
        ("codex-acp",),
        project_provider="codex",
    ),
    "opencode": AdapterSpec(
        "opencode",
        "OpenCode",
        ("opencode", "acp"),
        project_provider="opencode",
    ),
    "claude": AdapterSpec(
        "claude", "Claude Code", ("claude-agent-acp",), project_provider="claude"
    ),
    "pi": AdapterSpec("pi", "Pi", ("pi-acp",), project_provider="pi"),
    "cursor": AdapterSpec(
        "cursor", "Cursor Agent", ("cursor-agent", "acp"), project_provider="cursor"
    ),
    "grok-build": AdapterSpec(
        "grok-build",
        "Grok Build",
        ("grok", "agent", "stdio"),
        project_provider="grok-build",
    ),
}

# Keep a simple command view for configuration validation and CLI choices.
# AdapterSpec is the source of truth for all new code.
ACP_COMMANDS = {name: spec.command for name, spec in ADAPTER_REGISTRY.items()}


def adapter_spec(adapter):
    try:
        return ADAPTER_REGISTRY[adapter]
    except KeyError as exc:
        raise ValueError(f"unknown ACP adapter: {adapter}") from exc


def adapter_command(adapter, executable=None):
    command = list(adapter_spec(adapter).command)
    if executable:
        command[0] = executable
    return command


class ACPConnection:
    """One stdio reader for setup, settings and one cancellable prompt."""

    def __init__(self, proc):
        self.proc = proc
        self.ident = None
        self.options = []
        self.seq = 0

    async def write(self, **obj):
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **obj}).encode() + b"\n")
        await self.proc.stdin.drain()

    async def rpc(self, method, params, on_permission=None, on_update=None):
        self.seq += 1
        await self.write(id=self.seq, method=method, params=params)
        while True:
            line = await self.proc.stdout.readline()
            if not line:
                raise ChildProcessError("ACP process closed the stream before replying")
            packet = json.loads(line)
            if "method" not in packet and packet.get("id") == self.seq:
                if "error" in packet:
                    raise ValueError("ACP request failed")
                return packet["result"] or {}
            data = packet.get("params") or {}
            if packet.get("method") == "session/update":
                # Loading a session may replay its old transcript.
                if on_update and data.get("sessionId") == self.ident:
                    update = data["update"]
                    if update["sessionUpdate"] == "config_option_update":
                        self.options = update["configOptions"]
                    on_update(update)
            elif "id" in packet:
                if packet.get("method") == "session/request_permission":
                    result = {"outcome": {"outcome": "cancelled"}}
                    if on_permission and data.get("sessionId", self.ident) == self.ident:
                        result = await on_permission(data)
                    await self.write(id=packet["id"], result=result)
                else:
                    await self.write(
                        id=packet["id"], error={"code": -32601, "message": "Unavailable"}
                    )

    async def initialize(self):
        info = await self.rpc("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        if info["protocolVersion"] != 1:
            raise ValueError("unsupported ACP version")
        capabilities = info.get("agentCapabilities") or {}
        methods = capabilities.get("sessionCapabilities") or {}
        self.restore = None
        if isinstance(methods.get("resume"), dict):
            self.restore = "session/resume"
        elif capabilities.get("loadSession") is True:
            self.restore = "session/load"
        return info

    async def open(self, cwd, servers, native=None):
        params = {"cwd": str(cwd), "mcpServers": servers}
        if native:
            if not self.restore:
                raise ValueError("ACP client cannot resume the bound session")
            result = await self.rpc(self.restore, {**params, "sessionId": native})
            self.ident = native
        else:
            result = await self.rpc("session/new", params)
            self.ident = result["sessionId"]
        if not isinstance(self.ident, str) or not self.ident.strip() or len(self.ident) > 512:
            raise ValueError("invalid ACP session")
        self.options = result.get("configOptions") or []

    async def prompt(self, text, on_permission=None, on_update=None):
        chunks = []
        size = 0

        def update(item):
            nonlocal size
            if item["sessionUpdate"] == "tool_call":
                # Pre-tool commentary is transient, never the final answer.
                chunks.clear()
                size = 0
            elif item["sessionUpdate"] == "agent_message_chunk":
                content = item["content"]
                if content["type"] == "text" and size <= 8192:
                    size += len(content["text"])
                    chunks.append(content["text"])
                    if size > 8192:
                        if on_update is None:
                            raise ValueError("response exceeds limit")
                        # A phone projection may truncate text, never abort the native turn.
                        chunks[:] = ["".join(chunks)[:8191] + "…"]
            if on_update:
                on_update(item)

        result = await self.rpc(
            "session/prompt",
            {"sessionId": self.ident, "prompt": [{"type": "text", "text": text}]},
            on_permission,
            update,
        )
        return result["stopReason"], "".join(chunks)

    async def cancel(self):
        await self.write(method="session/cancel", params={"sessionId": self.ident})


async def acp(proc, cwd, prompt, servers, session=None, on_permission=None):
    client = ACPConnection(proc)
    init = await client.initialize()
    if prompt is None:
        info = init.get("agentInfo") or {}
        return {
            "protocolVersion": 1,
            "agent": info.get("name"),
            "version": info.get("version"),
            "authMethods": [m["id"] for m in init.get("authMethods", [])],
        }
    await client.open(cwd, servers, session.id if session else None)
    if session and client.restore:
        session.remember(client.ident)
    reason, text = await client.prompt(prompt, on_permission)
    if reason != "end_turn":
        raise ValueError("ACP turn incomplete")
    return {"text": text}
