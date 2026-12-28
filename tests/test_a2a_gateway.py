"""A2A Gateway contract tests against a real local Node."""

import asyncio

import aiohttp
import pytest

from link_node.__main__ import Node
from link_node.config import initialize


async def wait_file(path):
    for _ in range(100):
        if path.is_file():
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"missing {path}")


@pytest.mark.asyncio
async def test_a2a_card_message_task_and_auth(tmp_path):
    home = tmp_path / "node"
    initialize(home, "lab", ["bot"], human="owner")
    node = Node(home)
    runner = asyncio.create_task(node.run(None, 0))
    try:
        await wait_file(home / "a2a.url")
        base = (home / "a2a.url").read_text().strip() + "/bot"
        async with aiohttp.ClientSession() as client:
            async with client.get(base + "/.well-known/agent-card.json") as response:
                assert response.status == 200
                card = await response.json()
                assert card["name"] == "lab/bot"
                assert card["metadata"]["link.protocol"] == "link.a2a.v1"

            payload = {
                "jsonrpc": "2.0",
                "id": "send-1",
                "method": "message/send",
                "params": {
                    "message": {
                        "messageId": "mobile-1",
                        "role": "user",
                        "parts": [{"kind": "text", "text": "检查状态"}],
                    }
                },
            }
            async with client.post(base, json=payload) as response:
                assert response.status == 401

            headers = {"Authorization": "Bearer " + node.owner_key}
            async with client.post(base, json=payload, headers=headers) as response:
                assert response.status == 200
                sent = await response.json()
            task = sent["result"]["task"]
            assert task["id"] == "task-mobile-1"
            assert task["contextId"] == "mobile-1"
            assert task["status"]["state"] == "submitted"

            node.store.send(
                "lab/bot",
                "lab/owner",
                "状态正常",
                "message",
                threadId=task["contextId"],
                replyTo=task["metadata"]["link.eventId"],
            )

            payload.update(
                id="get-1",
                method="tasks/get",
                params={"id": task["id"]},
            )
            async with client.post(base, json=payload, headers=headers) as response:
                current = await response.json()
            assert current["result"]["task"]["metadata"]["link.eventId"]
            assert current["result"]["task"]["status"]["state"] == "completed"
            assert current["result"]["task"]["status"]["message"]["parts"][0]["text"] == "状态正常"
            assert current["result"]["task"]["history"][-1]["role"] == "agent"

            payload.update(id="stream-1", method="message/stream", params={
                "message": {
                    "messageId": "mobile-2",
                    "role": "user",
                    "parts": [{"kind": "text", "text": "继续"}],
                }
            })
            async with client.post(base, json=payload, headers=headers) as response:
                assert response.status == 200
                line = await response.content.readline()
                assert line.startswith(b"data: ")
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)


@pytest.mark.asyncio
async def test_a2a_task_uses_link_capability_policy(tmp_path):
    home = tmp_path / "node"
    initialize(home, "lab", ["bot"], human="owner")
    node = Node(home)
    node.cfg.agents["bot"].contacts["lab/owner"] = ["inspect"]
    runner = asyncio.create_task(node.run(None, 0))
    try:
        await wait_file(home / "a2a.url")
        base = (home / "a2a.url").read_text().strip() + "/bot"
        headers = {"Authorization": "Bearer " + node.owner_key}
        payload = {
            "jsonrpc": "2.0",
            "id": "task-1",
            "method": "message/send",
            "params": {
                "message": {
                    "messageId": "work-1",
                    "role": "user",
                    "parts": [{"kind": "text", "text": "检查服务"}],
                },
                "metadata": {"link": {"capability": "inspect"}},
            },
        }
        async with aiohttp.ClientSession() as client:
            async with client.post(base, json=payload, headers=headers) as response:
                result = await response.json()
        assert result["result"]["task"]["status"]["state"] == "submitted"
        row = node.store.db.execute("SELECT status FROM tasks").fetchone()
        assert row["status"] in {"ready", "approval"}
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
