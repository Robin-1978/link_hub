"""One-turn ACP fixture. The only path to the third agent is the supplied MCP service."""

import asyncio
import json
import os
import sys

from mcp import Client, StdioServerParameters, stdio_client


def read(method):
    packet = json.loads(input())
    assert packet["method"] == method
    return packet


def emit(**fields):
    print(json.dumps({"jsonrpc": "2.0", **fields}), flush=True)


async def delegate(server, prompt):
    params = StdioServerParameters(
        command=server["command"],
        args=server["args"],
        env={"PYTHONUSERBASE": os.environ["PYTHONUSERBASE"]}
        if "PYTHONUSERBASE" in os.environ
        else {},
    )
    async with Client(stdio_client(params), mode="legacy", read_timeout_seconds=25) as client:
        if len(sys.argv) > 1:
            from api_agent import review

            return await review(client, *sys.argv[1:], prompt)
        tools = {t.name for t in (await client.list_tools()).tools}
        assert tools == {
            "list_peers",
            "request_task",
            "send_message",
            "read_inbox",
            "read_evidence",
            "download_file",
        }
        peers = (await client.call_tool("list_peers", {})).structured_content
        assert peers["self"] == "beta/bot" and len(peers["peers"]) == 1
        peer = peers["peers"][0]
        inbox = (await client.call_tool("read_inbox", {})).structured_content
        for event in inbox["events"]:
            if event["kind"] == "result" and event["sender"] == peer["address"]:
                return event["text"]
        result = await client.call_tool(
            "request_task",
            {
                "to": peer["address"],
                "capability": peer["allowedOutgoingTasks"][0],
                "text": "Please supply the latest public software build tag for demo.",
            },
        )
        if result.is_error:
            raise RuntimeError("Subtask request failed")
        sent = result.structured_content
        reply = sent.get("reply")
        while not reply and sent.get("pending"):
            await asyncio.sleep(0.25)
            inbox = (await client.call_tool("read_inbox", {})).structured_content
            for event in inbox["events"]:
                if event["eventId"] == sent["eventId"] and event["delivery"] != "delivered":
                    raise RuntimeError("Subtask delivery was not confirmed")
                if event.get("replyTo") == sent["eventId"] and event["kind"] != "started":
                    reply = event
        if not reply or reply["kind"] != "result" or reply["sender"] != peer["address"]:
            raise RuntimeError("Expected a verified build tag from the lookup peer")
        return reply["text"]


init = read("initialize")
emit(id=init["id"], result={"protocolVersion": 1, "agentCapabilities": {}})
session = read("session/new")
(server,) = session["params"]["mcpServers"]
assert server["name"] == "link" and not server["env"]
emit(id=session["id"], result={"sessionId": "review"})
prompt = read("session/prompt")
answer = asyncio.run(delegate(server, prompt["params"]["prompt"][0]["text"]))
emit(
    method="session/update",
    params={
        "sessionId": "review",
        "update": {
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "text", "text": answer},
        },
    },
)
emit(id=prompt["id"], result={"stopReason": "end_turn"})
