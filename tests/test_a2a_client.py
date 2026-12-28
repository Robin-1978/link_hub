"""Contract tests for the outbound A2A client."""

import json

import aiohttp
import pytest
from aiohttp import web

from link_node.a2a_client import A2AClient


@pytest.fixture
async def a2a_server(unused_tcp_port):
    app = web.Application()

    async def card(request):
        return web.json_response({"name": "remote/agent", "capabilities": {"streaming": True}})

    async def rpc(request):
        assert request.headers.get("Authorization") == "Bearer test-token"
        packet = await request.json()
        method = packet["method"]
        if method == "message/send":
            return web.json_response(
                {
                    "jsonrpc": "2.0",
                    "id": packet["id"],
                    "result": {"task": {"id": "task-1", "status": {"state": "submitted"}}},
                }
            )
        if method == "tasks/get":
            return web.json_response(
                {
                    "jsonrpc": "2.0",
                    "id": packet["id"],
                    "result": {"task": {"id": packet["params"]["id"], "status": {"state": "completed"}}},
                }
            )
        if method == "tasks/cancel":
            return web.json_response(
                {
                    "jsonrpc": "2.0",
                    "id": packet["id"],
                    "result": {"task": {"id": packet["params"]["id"], "status": {"state": "canceled"}}},
                }
            )
        if method == "message/stream":
            stream = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await stream.prepare(request)
            for value in (
                {"jsonrpc": "2.0", "id": packet["id"], "result": {"task": {"id": "task-2"}}},
                {"task": {"id": "task-2"}, "status": {"state": "completed"}},
            ):
                await stream.write(("data: " + json.dumps(value) + "\n\n").encode())
            await stream.write_eof()
            return stream
        raise AssertionError(method)

    async def artifact(request):
        assert request.headers.get("Authorization") == "Bearer test-token"
        return web.Response(body=b"artifact bytes", content_type="application/octet-stream")

    app.router.add_get("/agent/.well-known/agent-card.json", card)
    app.router.add_post("/agent", rpc)
    app.router.add_get("/agent/artifacts/file", artifact)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", unused_tcp_port)
    await site.start()
    try:
        yield f"http://127.0.0.1:{unused_tcp_port}/agent"
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_a2a_client_card_send_tasks_stream_and_artifact(a2a_server, tmp_path):
    async with A2AClient(a2a_server, "test-token") as client:
        assert (await client.agent_card())["name"] == "remote/agent"
        task = await client.send_text("检查状态", context_id="ctx-1")
        assert task["id"] == "task-1"
        assert (await client.get_task("task-1"))["status"]["state"] == "completed"
        assert (await client.cancel_task("task-1"))["status"]["state"] == "canceled"
        messages = [
            value async for value in client.stream(client.message("继续检查"))
        ]
        assert messages[-1]["status"]["state"] == "completed"
        destination = await client.download_artifact(
            a2a_server + "/artifacts/file", tmp_path / "artifact.bin"
        )
        assert destination.read_bytes() == b"artifact bytes"


@pytest.mark.asyncio
async def test_a2a_client_rejects_cross_origin_artifact(a2a_server, tmp_path):
    async with A2AClient(a2a_server, "test-token") as client:
        with pytest.raises(ValueError, match="endpoint origin"):
            await client.download_artifact("https://example.com/file", tmp_path / "file")


@pytest.mark.asyncio
async def test_a2a_client_accepts_existing_session(a2a_server):
    async with aiohttp.ClientSession() as session:
        client = A2AClient(a2a_server, "test-token", session=session)
        assert (await client.get_task("task-1"))["id"] == "task-1"
        await client.close()
