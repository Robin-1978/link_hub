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


async def acp(proc, cwd, prompt, servers):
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
    session = await rpc(2, "session/new", {"cwd": str(cwd), "mcpServers": servers})
    result = await rpc(
        3,
        "session/prompt",
        {"sessionId": session["sessionId"], "prompt": [{"type": "text", "text": prompt}]},
    )
    if result["stopReason"] != "end_turn":
        raise ValueError("ACP turn incomplete")
    return {"text": "".join(chunks)}
