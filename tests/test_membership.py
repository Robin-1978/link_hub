import asyncio
import json
from contextlib import asynccontextmanager

import pytest
from test_console import TOKENS, client, lab, phase, post, state, wait
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from link_hub.__main__ import Relay
from link_node.__main__ import Node, bootstrap_node
from link_node.config import Hub, initialize
from link_node.owner_cli import call
from link_node.transport import connect_hub


async def test_live_request_number_and_exact_address(tmp_path):
    async with lab(tmp_path) as (relay, east, west), client(east) as a, client(west) as b:
        await wait(lambda: west.membership.online and east.membership.online)
        number = (await state(b))["membership"]["number"]
        assert number != east.membership.number and not relay.sockets
        await post(a, "request", name="bot", target=number, note="开发机")
        incoming = await phase(b, "confirm")
        assert incoming["peer"] == "east/bot" and incoming["note"] == "开发机"
        assert incoming["selectable"] and not relay.invites.paired("east", "west")
        await post(b, "decision", id=incoming["id"], action="approve", status=400)
        await post(b, "decision", id=incoming["id"], action="approve", name="agent")
        await phase(a, "paired")
        await phase(b, "paired")
        await wait(lambda: east.online and west.online)
        assert west.cfg.agents["agent"].contacts == {
            "west/owner": [],
            "east/bot": [],
        }
        assert east.cfg.agents["bot"].contacts == {
            "east/owner": [],
            "west/agent": [],
        }
        assert len(relay.sockets) == 2
        await post(b, "contact", name="agent", address="east/bot", allowed=["review"])
        await post(a, "request", name="bot", target="west/agent")
        exact = await phase(b, "confirm")
        assert not exact["selectable"] and exact["owner"] == "west/agent"
        await post(b, "decision", id=exact["id"], action="approve", name="bot", status=400)
        await post(b, "decision", id=exact["id"], action="approve")
        await phase(b, "paired")
        await phase(a, "paired")
        assert west.cfg.agents["agent"].contacts == {
            "west/owner": [],
            "east/bot": ["review"],
        }
        await relay.directory.online["east"].close()
        await wait(lambda: not east.membership.online)
        await wait(lambda: east.membership.online)
        assert east.online == {"west"}
    restored = Relay(TOKENS, [], str(tmp_path / "pairs.sqlite"))
    assert restored.directory.number("west") == number
    restored.invites.db.close()


async def test_no_contact_on_reject_cancel_or_unknown_name(tmp_path):
    async with lab(tmp_path) as (relay, east, west), client(east) as a, client(west) as b:
        await wait(lambda: east.membership.online and west.membership.online)
        for target in ["east", east.membership.number, "bad@name", "west/", "west/a/b"]:
            await post(a, "request", name="bot", target=target, status=400)
        await post(a, "request", name="bot", target="west/unknown")
        await phase(a, "rejected")
        await post(a, "request", name="bot", target="west")
        incoming = await phase(b, "confirm")
        await post(b, "decision", id=incoming["id"], action="reject")
        await phase(a, "rejected")
        await post(a, "request", name="bot", target="west")
        await phase(b, "confirm")
        await post(a, "decision", id=(await phase(a, "applying"))["id"], action="cancel")
        await phase(b, "failed")
        assert not relay.invites.paired("east", "west")
        assert not east.cfg.peers and not west.cfg.peers


async def test_rejected_request_allows_immediate_retry_after_transport_cleanup(
    tmp_path, monkeypatch
):
    closing, release = asyncio.Event(), asyncio.Event()

    @asynccontextmanager
    async def slow_close(cfg, route, limit):
        async with connect_hub(cfg, route, limit) as socket:
            yield socket
            if cfg.nodeId == "east":
                closing.set()
                await release.wait()

    monkeypatch.setattr("link_node.pairing.connect_hub", slow_close)
    async with lab(tmp_path) as (_, east, west), client(east) as a, client(west) as b:
        await wait(lambda: east.membership.online and west.membership.online)
        await post(a, "request", name="bot", target="west/unknown")
        await asyncio.wait_for(closing.wait(), 5)
        assert (await state(a))["pairing"]["status"] == "applying"
        release.set()
        await phase(a, "rejected")
        await post(a, "request", name="bot", target="west/agent")
        await phase(b, "confirm")


async def test_headless_enrollment_and_one_time_invite(tmp_path):
    tokens = {"alpha": "a" * 42}
    db = str(tmp_path / "pairs.sqlite")
    relay = Relay(tokens, [], db, ["alpha"])
    async with serve(relay.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        hub = Hub(url=f"ws://127.0.0.1:{port}/link", token=tokens["alpha"])
        for name in ("alpha", "linux"):
            async with connect(
                f"{hub.url}/{name}/enroll/v1",
                additional_headers={"Authorization": "Bearer " + "x" * 43},
                proxy=None,
            ) as ws:
                await asyncio.wait_for(ws.wait_closed(), 3)
                assert (ws.close_code, ws.close_reason) == (1008, "not authorized")
        nodes = []
        tasks = []
        for name in ["alpha", "linux", "other"]:
            home = tmp_path / name
            initialize(home, name, ["bot"], hub=hub if name == "alpha" else None)
            nodes.append(Node(home))
            tasks.append(asyncio.create_task(nodes[-1].run()))
        alpha, linux, other = nodes
        try:
            await wait(lambda: alpha.membership.online and (other.home / "owner.key").exists())
            assert not (alpha.home / "console.url").exists()
            link = (await call(alpha.home, "invite-node"))["link"]
            await call(linux.home, "join-hub", link=link)
            await wait(lambda: linux.membership.online)
            assert linux.cfg.hub.url == hub.url and linux.cfg.hub.token != hub.token
            assert "#join" not in (linux.home / "node.json").read_text()
            with pytest.raises(ValueError):
                await call(other.home, "join-hub", link=link)
            with pytest.raises(ValueError):
                await call(linux.home, "invite-node")
            assert not other.cfg.hub and not relay.directory.number("other")
            assert not linux.cfg.peers and not alpha.cfg.peers
            invite = await call(linux.home, "app-invite")
            assert json.loads(invite["invitation"])["admin"] and invite["qr"]
            await call(linux.home, "device-decision", id=invite["id"], action="cancel")
            assert linux.cfg.agents["owner"].human
            assert not (linux.home / "mcp-owner.json").exists()
        finally:
            for job in tasks:
                job.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    relay.invites.db.close()
    restored = Relay(tokens, [], db, ["alpha"])
    assert restored.directory.number("linux") == linux.membership.number
    assert linux.cfg.hub.token.encode() not in (tmp_path / "pairs.sqlite").read_bytes()
    restored.invites.db.close()


async def test_bootstrap_redeems_invite_without_starting_a_node_service(tmp_path):
    tokens = {"alpha": "a" * 42}
    db = str(tmp_path / "pairs.sqlite")
    relay = Relay(tokens, [], db, ["alpha"])
    async with serve(relay.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        hub = Hub(url=f"ws://127.0.0.1:{port}/link", token=tokens["alpha"])
        alpha_home = tmp_path / "alpha"
        initialize(alpha_home, "alpha", ["bot"], human="owner", hub=hub)
        alpha = Node(alpha_home)
        task = asyncio.create_task(alpha.run())
        try:
            await wait(lambda: alpha.membership.online)
            invite = (await call(alpha_home, "invite-node"))["link"]
            linux_home = tmp_path / "linux"
            await bootstrap_node(linux_home, "linux", ["opencode"], "owner", invite)
            cfg = json.loads((linux_home / "node.json").read_text())
            assert cfg["hub"]["url"] == hub.url
            assert cfg["hub"]["token"] != hub.token
            assert set(cfg["agents"]) == {"owner", "opencode"}
            assert not (linux_home / "joining.json").exists()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            alpha.store.db.close()
    relay.invites.db.close()


async def test_phone_and_browser_share_contact_approval(tmp_path):
    import test_devices as app

    initialize(tmp_path / "phone", "phone", ["unused"])
    async with lab(tmp_path) as (relay, east, west), client(east) as a, client(west) as b:
        await wait(lambda: east.membership.online and west.membership.online)
        site = relay, tmp_path
        ticket, token, _ = await app.bind(site, east, a, user="owner", admin=True)
        async with app.attach(site, ticket, token, "phone") as channel:

            async def manage(operation, **args):
                return await app.call(channel, "admin.action", operation=operation, data=args)

            view = (await app.call(channel, "events.subscribe"))["result"]["admin"]
            await post(b, "request", name="agent", target=view["membership"]["number"])
            pending = await phase(a, "confirm")
            assert (await asyncio.wait_for(channel.read(), 3))["method"] == "sync.changed"
            current = (await app.call(channel, "sync.snapshot"))["result"]["admin"]
            assert pending == current["pairing"]
            assert "result" in await manage(
                "decision", id=pending["id"], name="bot", action="approve"
            )
            await phase(b, "paired")
            await phase(a, "paired")
            await post(a, "decision", id=pending["id"], name="bot", action="approve", status=400)
            assert "result" in await manage(
                "contact", name="bot", address="west/agent", allowed=["review"]
            )
            assert east.cfg.agents["bot"].contacts == {
                "east/owner": [],
                "west/agent": ["review"],
            }
            assert "result" in await manage("request", name="owner", target="west/bot")
            incoming = await phase(b, "confirm")
            assert incoming["peer"] == "east/owner"
            await post(b, "decision", id=incoming["id"], action="approve")
            await phase(a, "paired")
            assert east.cfg.agents["owner"].contacts == {
                "east/bot": [],
                "east/agent": [],
                "west/bot": [],
            }
