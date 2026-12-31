import asyncio
import json
import stat
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from urllib.parse import urlsplit

import aiohttp
import pytest
from websockets.asyncio.server import serve

from link_hub.__main__ import Relay
from link_node.__main__ import Node
from link_node.config import Hub, initialize
from link_node.contacts import update
from link_node.local import require_private
from link_node.pairing import Pairing

TOKENS = {"east": "a" * 40, "west": "b" * 40}


async def wait(check, timeout=6):
    async def poll():
        while not (value := check()):
            await asyncio.sleep(0.03)
        return value

    return await asyncio.wait_for(poll(), timeout)


@asynccontextmanager
async def lab(root, enabled=True):
    async with AsyncExitStack() as stack:
        db = str(root / "pairs.sqlite") if enabled else None
        relay = Relay(TOKENS, [] if enabled else [["east", "west"]], db)
        if relay.invites:
            stack.callback(relay.invites.db.close)
        server = await stack.enter_async_context(serve(relay.handle, "127.0.0.1", 0))
        port = server.sockets[0].getsockname()[1]
        nodes = []
        for name, token in TOKENS.items():
            hub = Hub(url=f"ws://127.0.0.1:{port}/link", token=token)
            initialize(root / name, name, ["bot", "agent"], human="owner", hub=hub)
            node = Node(root / name)
            nodes.append(node)
            stack.callback(node.store.db.close)
            task = asyncio.create_task(node.run(0))

            async def stop(task=task):
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

            stack.push_async_callback(stop)
            await wait(lambda node=node: (node.home / "console.url").exists())
        yield relay, *nodes


def client(node, *, authorized=True):
    path = node.home / "console.url"
    if sys.platform == "win32":
        require_private(path.parent)
    else:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    url = urlsplit(path.read_text().strip())
    assert url.hostname == "127.0.0.1"
    headers = {"Authorization": "Bearer " + url.fragment} if authorized else {}
    return aiohttp.ClientSession(base_url=f"http://{url.netloc}", headers=headers)


async def post(c, command, status=200, **data):
    async with c.post("/api/" + command, json=data) as response:
        assert response.status == status, await response.text()
        return await response.json()


async def state(c, **query):
    async with c.get("/api/state", params=query) as response:
        assert response.status == 200
        return await response.json()


async def phase(c, status):
    for _ in range(120):
        item = (await state(c))["pairing"]
        if item.get("status") == status:
            return item
        await asyncio.sleep(0.03)
    pytest.fail(f"expected {status}, got {item.get('status')}")


async def offer(a, b):
    await post(a, "invite", name="owner")
    code = (await phase(a, "waiting"))["code"]
    await post(b, "join", name="bot", code=code)
    invite = await phase(a, "confirm")
    assert "code" not in invite and invite["peer"] == "west/bot"
    return code, invite["id"]


async def test_live_invitation_permissions_and_restart(tmp_path, monkeypatch):
    monkeypatch.setattr("aioice.ice.get_host_addresses", lambda **_: ["127.0.0.1"])
    async with lab(tmp_path) as (relay, east, west), client(east) as a, client(west) as b:
        code, ident = await offer(a, b)
        assert not relay.invites.paired("east", "west")
        assert not east.cfg.peers and not west.cfg.peers
        await post(a, "decision", id="expired", action="approve", status=400)
        await post(a, "decision", id=ident, action="approve")
        await phase(a, "paired")
        await phase(b, "paired")
        await wait(lambda: east.paths.get("west") == west.paths.get("east") == "direct")
        assert east.cfg.agents["owner"].contacts == {
            "east/bot": [],
            "east/agent": [],
            "west/bot": [],
        }
        assert west.cfg.agents["bot"].contacts == {
            "west/owner": [],
            "east/owner": [],
        }
        assert west.cfg.agents["agent"].contacts == {"west/owner": []}
        assert not (east.home / "mcp-owner.json").exists()
        await post(a, "send", name="owner", to="west/bot", text="hello")
        await wait(lambda: west.store.recent("west/bot", "east/owner"))
        assert (await state(b, name="bot", peer="east/owner"))["messages"][0]["text"] == "hello"
        await post(b, "send", name="agent", to="east/owner", text="hello", status=400)
        await post(a, "send", name="owner", to="west/bot", text="check", capability="inspect")

        def last_delivery():
            return east.store.recent("east/owner", "west/bot")[-1]["delivery"]

        await wait(lambda: last_delivery() == "rejected")
        await post(b, "contact", name="bot", address="east/owner", allowed=["inspect"])
        task = await post(
            a, "send", name="owner", to="west/bot", text="check", capability="inspect"
        )
        await wait(lambda: last_delivery() == "delivered")
        await post(
            b, "task", name="bot", taskId=task["eventId"], version=1, action="complete", text="ok"
        )
        await wait(lambda: east.store.recent("east/owner", "west/bot")[-1]["text"] == "ok")
        await post(b, "join", name="agent", code=code)
        await phase(b, "failed")
        assert west.cfg.agents["agent"].contacts == {"west/owner": []}
        assert all(code.encode() not in p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    assert not (east.home / "console.url").exists()
    restored = Relay(TOKENS, [], str(tmp_path / "pairs.sqlite"))
    assert restored.invites.paired("west", "east")
    restored.invites.db.close()
    restored_node = Node(west.home)
    assert restored_node.cfg.agents["bot"].contacts == {
        "west/owner": [],
        "east/owner": ["inspect"],
    }
    restored_node.store.db.close()


async def test_rejection_and_cancel(tmp_path):
    async with lab(tmp_path) as (relay, east, west), client(east) as a, client(west) as b:
        _, ident = await offer(a, b)
        await post(a, "decision", id=ident, action="reject")
        await phase(a, "rejected")
        await phase(b, "rejected")
        await post(a, "invite", name="agent")
        pending = await phase(a, "waiting")
        await post(a, "decision", id=pending["id"], action="cancel")
        await wait(lambda: not relay.invites.waiting)
        assert not relay.invites.paired("east", "west")
        assert not east.cfg.peers and not west.cfg.peers


async def test_static_only_and_local_auth(tmp_path):
    async with (
        lab(tmp_path, False) as (_, east, _),
        client(east) as a,
        client(east, authorized=False) as anon,
    ):
        assert (await anon.get("/api/state")).status == 401
        assert (await a.get("/api/state", headers={"Host": "attacker.example"})).status == 403
        assert (
            await a.post(
                "/api/invite", json={"name": "owner"}, headers={"Origin": "https://other.example"}
            )
        ).status == 403
        assert (
            await anon.get(
                "/api/state", headers={"Authorization": "Bearer " + east.cfg.agents["bot"].token}
            )
        ).status == 401
        with pytest.raises(ValueError, match="unauthorized"):
            east.call(east.cfg.agents["owner"].token, "list_peers", {})
        async with a.get("/api/events") as stream:
            assert await asyncio.wait_for(stream.content.readline(), 2) == b"data: refresh\n"
        snapshot = json.dumps(await state(a))
        assert all(t not in snapshot for t in [*TOKENS.values(), east.cfg.agents["bot"].token])
        await post(a, "invite", name="bot")
        await phase(a, "failed")


async def test_no_pin_replacement(tmp_path):
    async with lab(tmp_path) as (_, east, west):
        initialize(tmp_path / "different", "west", ["user"])
        orig = (west.home / "west.crt").read_text()
        update(east, "owner", "west/bot", [], certificate=orig)
        with pytest.raises(ValueError, match="证书"):
            update(
                east,
                "owner",
                "west/bot",
                [],
                certificate=(tmp_path / "different" / "west.crt").read_text(),
            )
        assert (east.home / "peers/west.crt").read_text() == orig
        update(east, "owner", "west/bot", None)
        assert not east.cfg.peers
        with pytest.raises(ValueError):
            Pairing(east).start("owner", "garbage")


async def test_invite_expires_without_persisting(tmp_path, monkeypatch):
    monkeypatch.setattr("link_node.pairing.LIFETIME", 0.4)
    async with lab(tmp_path) as (relay, east, west), client(east) as a, client(west) as b:
        await post(a, "invite", name="owner")
        pending = await phase(a, "waiting")
        await post(a, "invite", name="bot", status=400)
        await post(a, "join", name="bot", code=pending["code"], status=400)
        assert "code" not in await phase(a, "expired")
        await wait(lambda: not relay.invites.waiting)
        await post(b, "join", name="bot", code=pending["code"])
        await phase(b, "failed")
        assert not relay.invites.paired("east", "west")


async def test_console_multi_identity_without_hub(tmp_path):
    path = tmp_path / "local"
    initialize(path, "local", [], human="robin")
    node = Node(path)
    task = asyncio.create_task(node.run(0))
    try:
        await wait(lambda: (path / "console.url").exists())
        async with client(node) as c:
            await post(c, "identity", name="worker", human=False)
            await post(c, "identity", name="user", human=True)
            await post(c, "identity", name="worker", human=True, status=400)
            await post(c, "identity", name="../bad", human=False, status=400)
            await post(c, "invite", name="robin", status=400)
            await post(c, "local", name="robin", other="worker")
            await post(c, "send", name="robin", to="local/worker", text="hello")
            assert not (path / "mcp-user.json").exists()
            profile = path / "mcp-worker.json"
            if sys.platform == "win32":
                require_private(profile.parent)
            else:
                assert stat.S_IMODE(profile.stat().st_mode) == 0o600
            token = json.loads(profile.read_text())["token"]
            assert node.call(token, "list_peers", {})["peers"][0]["path"] == "local"
            assert node.call(token, "read_inbox", {})["events"][0]["sender"] == "local/robin"
            assert node.store.read("local/user")["events"] == []
            await post(c, "contact", name="worker", address="local/robin", allowed=["review"])
            await post(c, "local", name="robin", other="worker")
            record = await post(
                c, "send", name="robin", to="local/worker", text="check", capability="review"
            )
            await post(c, "contact", name="robin", address="local/worker", allowed=None, status=400)
            await post(
                c, "task", name="worker", version=1, taskId=record["eventId"], action="cancel"
            )
            # The local owner route is a system link and cannot be removed.
            await post(c, "contact", name="robin", address="local/worker", allowed=None, status=400)
            assert not node.links
            assert node.cfg.agents["robin"].contacts == {"local/worker": []}
            assert node.cfg.agents["worker"].contacts == {"local/robin": ["review"]}
            await post(c, "send", name="robin", to="local/worker", text="hello")
            for resource in ("/", "/app.js", "/app.css"):
                async with c.get(resource) as resp:
                    assert resp.status == 200
                    assert token not in await resp.text()
                    assert resp.headers["cache-control"] == "no-store"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_new_agents_always_get_the_internal_owner_route(tmp_path):
    path = tmp_path / "node"
    initialize(path, "local", ["opencode"], human="owner")
    raw = json.loads((path / "node.json").read_text())
    assert raw["agents"]["opencode"]["contacts"] == {"local/owner": []}
    assert raw["agents"]["owner"]["contacts"] == {"local/opencode": []}
    # Simulate a node created by the old flow, where an Agent was added without
    # the reciprocal local owner contact.
    raw["agents"]["opencode"]["contacts"] = {}
    raw["agents"]["opencode"]["chatFrom"] = []
    (path / "node.json").write_text(json.dumps(raw))
    node = Node(path)
    try:
        assert node.cfg.agents["opencode"].contacts == {"local/owner": []}
        assert node.cfg.agents["opencode"].chatFrom == ["local/owner"]
        assert node.cfg.agents["owner"].contacts == {"local/opencode": []}
        info = node.management.identity("opencode")
        assert info["peers"][0]["address"] == "local/owner"
        assert info["peers"][0]["internal"] is True

        node.management.owner_action(
            "identity", json.dumps({"name": "new-agent", "human": False}).encode()
        )
        assert node.cfg.agents["new-agent"].contacts == {"local/owner": []}
        assert node.cfg.agents["owner"].contacts["local/new-agent"] == []
    finally:
        node.store.db.close()


async def test_contact_change_preserves_external_edits(tmp_path):
    async with lab(tmp_path) as (_, east, _), client(east) as a:
        path = east.home / "node.json"
        before = json.loads(path.read_text())
        before["hub"]["token"] = "x" * 40
        path.write_text(json.dumps(before))
        await post(a, "local", name="agent", other="bot", status=400)
        assert east.cfg.agents["bot"].contacts == {"east/owner": []}
        assert json.loads(path.read_text()) == before


async def test_multiple_agents_share_one_connection_not_permissions(tmp_path):
    async with lab(tmp_path) as (relay, east, west), client(east) as a, client(west) as b:
        for name in ["bot", "agent"]:
            await post(a, "invite", name=name)
            pending = await phase(a, "waiting")
            await post(b, "join", name=name, code=pending["code"])
            await phase(a, "confirm")
            await post(a, "decision", id=pending["id"], action="approve")
            await phase(a, "paired")
            await phase(b, "paired")
            await wait(lambda: east.online and west.online)
        assert len(relay.sockets) == 2
        connection = east.links["west"]
        await post(a, "contact", name="bot", address="west/bot", allowed=["review"])
        assert east.cfg.agents["agent"].contacts == {
            "east/owner": [],
            "west/agent": [],
        }
        await post(a, "send", name="agent", to="west/bot", text="wrong identity", status=400)
        await post(a, "contact", name="bot", address="west/bot", allowed=None)
        await post(a, "send", name="bot", to="west/bot", text="removed", status=400)
        await post(a, "send", name="agent", to="west/agent", text="still connected")
        result = await wait(lambda: west.store.recent("west/agent", "east/agent"))
        assert result[0]["text"] == "still connected"
        assert not west.store.read("west/bot")["events"]
        assert east.links["west"] is connection and not connection.done()
        await post(a, "contact", name="agent", address="west/agent", allowed=None)
        await wait(lambda: not east.online and not west.online)
