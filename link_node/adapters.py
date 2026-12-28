"""Generic ACP transport plus the local adapter registry.

Codex and OpenCode also have provider-specific project projections in
``codex_adapter.py`` and ``opencode_adapter.py``. Those files handle native
session listings, queues and diffs. This module stays provider-neutral and
only knows how to launch and speak ACP.
"""

from dataclasses import dataclass
import json


ADAPTER_OPERATIONS = frozenset(
    {"probe", "start", "emit", "inspect", "stream", "resume", "cancel"}
)
ACP_OPERATIONS = ADAPTER_OPERATIONS - {"inspect"}


@dataclass(frozen=True)
class AdapterSpec:
    """A launch recipe and metadata for one local Agent runtime."""

    name: str
    label: str
    command: tuple[str, ...]
    protocol: str = "acp"
    project_provider: str | None = None
    capabilities: frozenset[str] = ACP_OPERATIONS


ADAPTER_REGISTRY = {
    "codex": AdapterSpec(
        "codex",
        "Codex",
        ("codex-acp",),
        project_provider="codex",
        capabilities=ADAPTER_OPERATIONS,
    ),
    "opencode": AdapterSpec(
        "opencode",
        "OpenCode",
        ("opencode", "acp"),
        project_provider="opencode",
        capabilities=ADAPTER_OPERATIONS,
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


def adapter_capabilities(adapter):
    """Return the declared lifecycle operations for a registry entry.

    The declaration is intentionally separate from runtime probing.  A
    provider may advertise ``resume`` or ``stream`` and still fail a probe on
    a particular installed version.  Callers must use the probe result before
    enabling a UI action.
    """

    return frozenset(adapter_spec(adapter).capabilities)


def adapter_descriptor(adapter):
    """Return a redacted, serializable registry descriptor for Agent Cards."""

    spec = adapter_spec(adapter)
    return {
        "id": spec.name,
        "label": spec.label,
        "protocol": spec.protocol,
        "projectProvider": spec.project_provider,
        "capabilities": sorted(spec.capabilities),
    }


async def acp(proc, cwd, prompt, servers, session=None, on_permission=None):
    async def write(obj):
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", **obj}).encode() + b"\n")
        await proc.stdin.drain()

    chunks = []
    size = 0

    async def rpc(i, method, params):
        nonlocal size
        await write({"id": i, "method": method, "params": params})
        while True:
            line = await proc.stdout.readline()
            if not line:
                raise ChildProcessError("ACP process closed the stream before replying")
            packet = json.loads(line)
            if "method" not in packet and packet.get("id") == i:
                if "error" in packet:
                    raise ValueError("ACP request failed")
                return packet["result"]
            if packet.get("method") == "session/update":
                if (
                    method != "session/prompt"
                    or packet["params"]["sessionId"] != params["sessionId"]
                ):
                    continue
                update = packet["params"]["update"]
                if update["sessionUpdate"] == "tool_call":
                    # Text before a tool call is progress, not the answer to return to the requester.
                    chunks.clear()
                    size = 0
                elif update["sessionUpdate"] == "agent_message_chunk":
                    content = update["content"]
                    if content["type"] == "text":
                        size += len(content["text"])
                        if size > 8192:
                            raise ValueError("response exceeds limit")
                        chunks.append(content["text"])
            elif "id" in packet:
                if packet.get("method") == "session/request_permission":
                    if on_permission is None:
                        result = {"outcome": {"outcome": "cancelled"}}
                    else:
                        result = await on_permission(packet.get("params") or {})
                    await write({"id": packet["id"], "result": result})
                else:
                    await write(
                        {"id": packet["id"], "error": {"code": -32601, "message": "Unavailable"}}
                    )

    init = await rpc(1, "initialize", {"protocolVersion": 1, "clientCapabilities": {}})
    if init["protocolVersion"] != 1:
        raise ValueError("unsupported ACP version")
    if prompt is None:
        info = init.get("agentInfo") or {}
        return {
            "protocolVersion": 1,
            "agent": info.get("name"),
            "version": info.get("version"),
            "authMethods": [m["id"] for m in init.get("authMethods", [])],
        }
    capabilities = init.get("agentCapabilities") or {}
    methods = capabilities.get("sessionCapabilities") or {}
    restore = None
    if isinstance(methods.get("resume"), dict):
        restore = "session/resume"
    elif capabilities.get("loadSession") is True:
        restore = "session/load"
    options = {"cwd": str(cwd), "mcpServers": servers}
    if session and session.id and restore:
        # session/load can replay old session/update notifications. rpc ignores
        # them until the prompt. Never retry a failed turn as a new prompt.
        session_id = session.id
        await rpc(2, restore, {**options, "sessionId": session_id})
    else:
        session_id = (await rpc(2, "session/new", options))["sessionId"]
        if session:
            if restore:
                session.remember(session_id)
            else:
                session.id = None
    result = await rpc(
        3,
        "session/prompt",
        {"sessionId": session_id, "prompt": [{"type": "text", "text": prompt}]},
    )
    if result["stopReason"] != "end_turn":
        raise ValueError("ACP turn incomplete")
    return {"text": "".join(chunks)}
