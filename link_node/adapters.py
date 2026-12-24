"""ACP stdio commands and shared ACP v1 session handling for all supported agents."""

import json

ACP_COMMANDS = {
    "codex": ("codex-acp",),
    "claude": ("claude-agent-acp",),
    "cursor": ("cursor-agent", "acp"),
    "opencode": ("opencode", "acp"),
}


def adapter_command(adapter, executable=None):
    command = list(ACP_COMMANDS[adapter])
    if executable:
        command[0] = executable
    return command


async def acp(proc, cwd, prompt, servers, session=None, *, chat_only=False):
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
                if (
                    chat_only
                    and not servers
                    and update["sessionUpdate"] in {"tool_call", "tool_call_update"}
                ):
                    # Never return a tool-assisted answer over a chat grant.
                    # The runner itself still needs a local sandbox.
                    raise ValueError("unexpected chat tool call")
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
                # The node offers no implicit file, terminal or approval access.
                if packet.get("method") == "session/request_permission":
                    await write(
                        {"id": packet["id"], "result": {"outcome": {"outcome": "cancelled"}}}
                    )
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
