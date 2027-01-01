"""Exercise the public device wire format against a real WSS relay and node."""

import asyncio
import hashlib
import json
import secrets
import ssl
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from test_console import client, post, state, wait
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from link_hub.__main__ import Relay
from link_node.__main__ import Node
from link_node.config import Direct, Hub, initialize
from link_node.transport import TLSStream


@pytest.fixture
async def site(tmp_path):
    for name in ["localhost", "phone", "tablet"]:
        initialize(tmp_path / name, name, ["unused"])
    secure = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    cert = tmp_path / "localhost/localhost.crt"
    secure.load_cert_chain(cert, tmp_path / "localhost/node.key")
    relay = Relay({"east": "e" * 40}, [])
    async with serve(relay.handle, "127.0.0.1", 0, ssl=secure) as server:
        port = server.sockets[0].getsockname()[1]
        hub = Hub(url=f"wss://localhost:{port}/link", token="e" * 40, ca=str(cert))
        initialize(tmp_path / "east", "east", ["bot"], human="robin", hub=hub)
        yield relay, tmp_path
    assert not relay.devices


@asynccontextmanager
async def running(site, name="east"):
    _, root = site
    node = Node(root / name)
    job = asyncio.create_task(node.run(0))
    try:
        await wait(lambda: (node.home / "console.url").exists())
        async with client(node) as owner:
            yield node, owner
    finally:
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


@asynccontextmanager
async def attach(site, ticket, token, device=None, protocol="link.device.v1"):
    relay, root = site
    route = digest(token)
    await wait(
        lambda: ("east", route) in relay.devices and not relay.devices["east", route][1].done()
    )
    outer = (
        ssl.create_default_context(cafile=root / "localhost/localhost.crt")
        if ticket["hub"].startswith("wss:")
        else None
    )
    url = ticket["hub"] + "/east/attach/" + route
    async with connect(
        url,
        ssl=outer,
        proxy=None,
        happy_eyeballs_delay=0.25,
        additional_headers={"Authorization": "Bearer " + token},
    ) as ws:
        yield await authenticated(ws, root, ticket, device, protocol)


async def authenticated(stream, root, ticket, device, protocol="link.device.v1"):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    # The invitation contains only a SHA-256 pin, no node private credentials.
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.set_alpn_protocols([protocol])
    if device:
        context.load_cert_chain(root / device / f"{device}.crt", root / device / "node.key")
    channel = TLSStream(stream, context, server=False, peer=ticket["node"])
    await asyncio.wait_for(channel.handshake(), 4)
    assert channel.tls.selected_alpn_protocol() == "link.device.v1"
    assert hashlib.sha256(channel.tls.getpeercert(True)).digest().hex(":") == ticket["fingerprint"]
    return channel


@asynccontextmanager
async def direct_device(site, ticket, channel, device="phone"):
    from aiortc import RTCSessionDescription

    from link_node.direct import Pipe

    pipe = Pipe(None)
    try:
        await pipe.pc.setLocalDescription(await pipe.pc.createOffer())
        reply = await call(channel, "device.offer", sdp=pipe.pc.localDescription.sdp)
        answer = RTCSessionDescription(sdp=reply["result"]["sdp"], type="answer")
        await pipe.pc.setRemoteDescription(answer)
        await asyncio.wait_for(pipe.wait_open(), 5)
        yield await authenticated(pipe, site[1], ticket, device)
    finally:
        await pipe.pc.close()


def rpc(method, **params):
    return {"jsonrpc": "2.0", "id": secrets.token_hex(8), "method": method, "params": params}


async def call(channel, method, **params):
    request = rpc(method, **params)
    await channel.send(request)
    while True:
        packet = await asyncio.wait_for(channel.read(), 4)
        if packet.get("method") == "sync.changed":
            continue
        assert packet["id"] == request["id"]
        return packet


async def bind(
    site, node, owner, device="phone", user="robin", write=False, approve=True, admin=False
):
    issued = (
        await post(owner, "app-invite")
        if admin
        else await post(owner, "device-invite", name=user, writable=write)
    )
    ticket = json.loads(issued["invitation"])
    assert issued["qr"] and ticket["owner"] == user
    root = site[1]
    token = secrets.token_urlsafe(32)
    pem = (root / device / f"{device}.crt").read_text()
    ident = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
    async with attach(site, ticket, ticket["ticket"]) as channel:
        req = rpc("device.bind", code=ticket["code"], routeToken=token, certificate=pem)
        await channel.send(req)
        await wait(lambda: node.devices.pending.get("status") == "confirm")
        snapshot = await state(owner)
        for value in [ticket["code"], ticket["ticket"], token, node.cfg.hub.token]:
            assert value not in json.dumps(snapshot)
        pending = snapshot["devices"]["pending"]
        assert pending["fingerprint"].replace(":", "") == ident
        await post(
            owner, "device-decision", id=pending["id"], action="approve" if approve else "reject"
        )
        assert (await asyncio.wait_for(channel.read(), 4))["result"] == {
            "id": ident,
            "approved": approve,
        }
    await wait(lambda: node.devices.invitation.done())
    # The relay finishes its own WebSocket close after the node drops its end.
    await wait(lambda: ("east", digest(ticket["ticket"])) not in site[0].devices)
    return ticket, token, ident


async def test_direct_device_survives_relay_loss_and_honors_revocation(site, monkeypatch):
    monkeypatch.setattr("aioice.ice.get_host_addresses", lambda **_: ["127.0.0.1"])
    async with running(site) as (node, owner):
        await post(owner, "local", name="robin", other="bot")
        ticket, token, ident = await bind(site, node, owner, write=True)
        async with attach(site, ticket, token, "phone") as relay:
            assert (await call(relay, "events.subscribe"))["result"]["p2p"] == "host"
            async with direct_device(site, ticket, relay) as direct:
                await call(direct, "events.subscribe")
                assert node.devices.direct == {ident}
                await relay.ws.close()
                await wait(lambda: not site[0].devices)
                result = await call(
                    direct, "message.send", to="east/bot", text="ok", clientRequestId="test"
                )
                assert result["result"]["eventId"]
                assert node.devices.state()["bindings"][0]["path"] == "direct"
                await post(owner, "device-revoke", id=ident)
                await wait(lambda: not node.devices.online)
                assert not node.devices.direct
                await wait(lambda: direct.ws.done)


async def test_device_direct_certificate_scope(site, monkeypatch):
    monkeypatch.setattr("aioice.ice.get_host_addresses", lambda **_: ["127.0.0.1"])
    async with running(site) as (node, owner):
        ticket, token, _ = await bind(site, node, owner)
        async with attach(site, ticket, token, "phone") as relay:
            bad = await call(relay, "device.offer", sdp="m=video 5004 RTP/AVP 96")
            assert bad["error"]["code"] == -32602
        async with attach(site, ticket, token, "phone") as relay:
            with pytest.raises((ssl.SSLError, EOFError, ConnectionError)):
                async with direct_device(site, ticket, relay, "tablet") as wrong:
                    await call(wrong, "events.subscribe")
            assert not node.devices.direct
            assert (await call(relay, "sync.snapshot"))["result"]["self"] == "east/robin"


async def test_device_direct_fallback(site, monkeypatch):
    monkeypatch.setattr("aioice.ice.get_host_addresses", lambda **_: ["127.0.0.1"])
    async with running(site) as (node, owner):
        ticket, token, ident = await bind(site, node, owner)
        async with attach(site, ticket, token, "phone") as relay:
            async with direct_device(site, ticket, relay) as direct:
                assert not (await call(direct, "events.subscribe"))["result"]["writable"]
                assert node.devices.direct == {ident}
                denied = await call(
                    direct, "message.send", to="east/bot", text="no", clientRequestId="test"
                )
                assert denied["error"]["code"] == -32003
            await wait(lambda: not node.devices.direct)
            assert node.devices.state()["bindings"][0]["path"] == "relay"
            assert (await call(relay, "sync.snapshot"))["result"]["self"] == "east/robin"


async def test_device_can_disable_direct(site):
    async with running(site) as (node, owner):
        node.cfg.direct = Direct(devices=False)
        ticket, token, _ = await bind(site, node, owner)
        async with attach(site, ticket, token, "phone") as relay:
            assert "p2p" not in (await call(relay, "events.subscribe"))["result"]
            assert (await call(relay, "device.offer", sdp="no"))["error"]["code"] == -32602
            assert not node.devices.direct


async def test_bound_device_survives_restart_and_revocation_is_immediate(site):
    async with running(site) as (node, owner):
        await post(owner, "local", name="robin", other="bot")
        await post(owner, "device-invite", name="bot", status=400)
        ticket, token, ident = await bind(site, node, owner)
        async with attach(site, ticket, token, "phone") as channel:
            view = (await call(channel, "sync.snapshot"))["result"]
            assert view["self"] == "east/robin" and not view["writable"]
            assert "identities" not in view and "devices" not in view
            assert (
                await call(channel, "message.send", to="east/bot", text="no", clientRequestId="a")
            )["error"]["code"] == -32003
            assert (await call(channel, "sync.snapshot", name="bot"))["error"]["code"] == -32602
            for method in (
                "device.revoke",
                "device.bind",
                "identity",
                "claim_task",
                "node.operate",
            ):
                assert (await call(channel, method))["error"]["code"] == -32601
    async with running(site) as (node, owner):
        async with attach(site, ticket, token, "phone") as channel:
            assert (await call(channel, "events.subscribe"))["result"]["self"] == "east/robin"
            await post(owner, "device-revoke", id=ident)
            with pytest.raises((ConnectionClosed, EOFError)):
                await asyncio.wait_for(channel.read(), 3)
        assert not node.devices.state()["bindings"]
        await wait(lambda: not site[0].devices)
    async with running(site) as (node, _):
        assert not node.devices.listeners


async def test_messaging_scoped_refresh_and_idempotent_replay(site):
    async with running(site) as (node, owner):
        await post(owner, "identity", name="other", human=True)
        for name in ("robin", "other"):
            await post(owner, "local", name=name, other="bot")
        await post(owner, "contact", name="bot", address="east/robin", allowed=["review"])
        ticket, token, _ = await bind(site, node, owner, write=True)
        msg = {"to": "east/bot", "text": "hello", "clientRequestId": "mobile-1"}
        async with attach(site, ticket, token, "phone") as channel:
            assert (await call(channel, "events.subscribe"))["result"]["writable"]
            await post(owner, "send", name="other", to="east/bot", text="private")
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(channel.read(), 0.65)
            await post(owner, "send", name="bot", to="east/robin", text="welcome")
            signal = await asyncio.wait_for(channel.read(), 2)
            assert signal["method"] == "sync.changed"
            assert signal["params"]["changes"]["east/robin"]["peers"] == ["east/bot"]
            assert (await call(channel, "message.send", **msg, name="other"))["error"][
                "code"
            ] == -32602
            first = (await call(channel, "message.send", **msg))["result"]
        async with attach(site, ticket, token, "phone") as channel:
            assert (await call(channel, "message.send", **msg))["result"] == first
            assert "error" in await call(channel, "message.send", **(msg | {"text": "changed"}))
            assert "error" in await call(channel, "message.list", peer="east/other")
            page = (await call(channel, "message.list", peer="east/bot", limit=1))["result"]
            assert [e["text"] for e in page["events"]] == ["hello"]
            older = (
                await call(channel, "message.list", peer="east/bot", before=page["nextBefore"])
            )["result"]
            assert [e["text"] for e in older["events"]] == ["welcome"]
            task = msg | {"capability": "review", "clientRequestId": "mobile-2"}
            result = (await call(channel, "task.create", **task))["result"]
            assert (await call(channel, "task.create", **task))["result"] == result
            events = (await call(channel, "case.get", caseId=result["caseId"]))["result"]["events"]
            assert len(events) == 1 and events[0]["eventId"] == result["eventId"]
            assert node.store.db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1


def enable_chat_runner(home):
    from test_sessions import ADAPTER

    path = home / "node.json"
    cfg = json.loads(path.read_bytes())
    cfg["agents"]["bot"]["runner"] = {
        "kind": "acp",
        "argv": [sys.executable, "-c", ADAPTER, "resume"],
    }
    path.write_text(json.dumps(cfg))


async def test_phone_chat_grant_and_replay_without_task_access(site):
    enable_chat_runner(site[1] / "east")
    async with running(site) as (node, owner):
        await post(owner, "local", name="robin", other="bot")
        ticket, token, _ = await bind(site, node, owner, admin=True)
        async with attach(site, ticket, token, "phone") as phone:
            policy = {"name": "bot", "address": "east/robin", "allowed": []}
            msg = {"to": "east/bot", "text": "hello", "threadId": "t-one", "clientRequestId": "chat-1"}
            before = (await call(phone, "sync.snapshot"))["result"]
            assert before["peers"][0]["chatActive"] is True
            await post(owner, "contact", **policy, autoReply=False)
            await post(owner, "local", name="robin", other="bot")
            assert not (await call(phone, "sync.snapshot"))["result"]["peers"][0]["chatActive"]
            await call(phone, "message.send", **(msg | {"clientRequestId": "old"}))
            grant = {"operation": "contact", "data": policy | {"autoReply": True}}
            assert "result" in await call(phone, "admin.action", **grant)
            # An earlier client editing the task list must not reset chat.
            await post(owner, "contact", **policy)
            after = (await call(phone, "sync.snapshot"))["result"]
            assert after["peers"][0]["chatActive"] is True
            bot = next(i for i in after["admin"]["identities"] if i["name"] == "bot")
            assert bot["peers"][0]["autoReply"] is True
            assert bot["peers"][0]["allowedIncomingTasks"] == []
            first = (await call(phone, "message.send", **msg))["result"]
            assert (await call(phone, "message.send", **msg))["result"] == first
            await wait(
                lambda: any(
                    event["kind"] == "message"
                    and event.get("replyTo") == first["eventId"]
                    for event in node.store.read("east/robin")["events"]
                )
            )
            page = (await call(phone, "message.list", peer="east/bot"))["result"]
            old, sent = page["events"][:2]
            replies = [
                event
                for event in page["events"]
                if event["kind"] == "message" and event.get("replyTo") == first["eventId"]
            ]
            started = [event for event in page["events"] if event["kind"] == "started"]
            assert started and old["eventId"] != sent["eventId"] == first["eventId"]
            reply = replies[-1]
            assert reply["text"] == "1" and reply["threadId"] == "t-one"
            assert "error" in await call(
                phone, "task.create", **(msg | {"clientRequestId": "bad", "capability": "review"})
            )
            assert not node.store.db.execute("SELECT 1 FROM tasks").fetchone()
            assert node.store.db.execute("SELECT 1 FROM native_sessions").fetchone()
            await post(owner, "contact", **policy, autoReply=False)
            assert not node.store.db.execute("SELECT 1 FROM native_sessions").fetchone()
            await post(owner, "contact", **policy, autoReply=True)
            await post(
                owner,
                "contact",
                name="robin",
                address="east/bot",
                allowed=None,
                status=400,
            )
            assert node.cfg.agents["bot"].chatFrom == ["east/robin"]


async def test_approval_and_certificate_are_both_required(site):
    async with running(site) as (node, owner):
        await bind(site, node, owner, approve=False)
        assert not node.devices.listeners
        ticket, token, _ = await bind(site, node, owner)
        for device in ("tablet", None):
            with pytest.raises((ConnectionClosed, EOFError, ssl.SSLError)):
                async with attach(site, ticket, token, device) as channel:
                    await call(channel, "sync.snapshot")
        async with attach(site, ticket, token, "phone") as channel:
            assert "result" in await call(channel, "sync.snapshot")
        assert not site[0].sockets and not site[0].allowed


async def test_separate_bindings_keep_their_user_scope(site):
    async with running(site) as (node, owner):
        await post(owner, "identity", name="alice", human=True)
        await post(owner, "local", name="robin", other="bot")
        first, key1, one = await bind(site, node, owner, write=True)
        second, key2, _ = await bind(site, node, owner, device="tablet", user="alice")
        async with (
            attach(site, first, key1, "phone") as phone,
            attach(site, second, key2, "tablet") as tablet,
        ):
            assert (await call(phone, "sync.snapshot"))["result"]["writable"]
            assert not (await call(tablet, "sync.snapshot"))["result"]["peers"]
            await post(owner, "device-revoke", id=one)
            assert (await call(tablet, "sync.snapshot"))["result"]["self"] == "east/alice"
        path = node.home / "node.json"
        cfg = json.loads(path.read_text())
        cfg["agents"]["alice"]["token"] = secrets.token_urlsafe(32)
        path.write_text(json.dumps(cfg))
    async with running(site) as (node, _):
        assert not node.devices.state()["bindings"]


async def test_route_does_not_replace_binding_secret_or_owner_consent(site, monkeypatch):
    async with running(site) as (node, owner):
        invite = await post(owner, "device-invite", name="robin")
        ticket = json.loads(invite["invitation"])
        await post(owner, "device-decision", id=invite["id"], action="approve", status=400)
        async with attach(site, ticket, ticket["ticket"]) as channel:
            await channel.send(
                rpc(
                    "device.bind",
                    code=secrets.token_urlsafe(32),
                    routeToken=secrets.token_urlsafe(32),
                    certificate=(site[1] / "phone/phone.crt").read_text(),
                )
            )
            with pytest.raises(ConnectionClosed):
                await asyncio.wait_for(channel.read(), 2)
        await wait(lambda: node.devices.invitation.done())
        assert node.devices.pending["status"] == "failed"
        monkeypatch.setattr("link_node.devices.LIFETIME", 0.5)
        await post(owner, "device-invite", name="robin")
        await wait(lambda: node.devices.pending.get("status") == "expired")
        await wait(lambda: not site[0].devices)
        assert not node.devices.listeners


async def test_device_receives_receipt_only_changes(site):
    from link_node.contacts import update

    async with running(site) as (node, owner):
        update(
            node, "robin", "tablet/bot", [], certificate=(site[1] / "tablet/tablet.crt").read_text()
        )
        ticket, token, _ = await bind(site, node, owner, write=True)
        async with attach(site, ticket, token, "phone") as channel:
            peer = "tablet/bot"
            assert "result" in await call(
                channel, "message.send", to=peer, text="ping", clientRequestId="ack"
            )
            await call(channel, "events.subscribe")
            initial = (await call(channel, "message.sync", peer=peer))["result"]
            assert initial["entries"][0]["event"]["delivery"] == "queued"
            seq, _ = node.store.pending("tablet")
            node.store.ack(seq, True)
            signal = await asyncio.wait_for(channel.read(), 2)
            assert signal["method"] == "sync.changed"
            assert signal["params"]["changes"]["east/robin"]["peers"] == ["tablet/bot"]
            delta = (await call(channel, "message.sync", peer=peer, after=initial["cursor"]))[
                "result"
            ]
            (changed,) = delta["entries"]
            assert changed["seq"] == initial["entries"][0]["seq"] == seq
            assert changed["event"]["delivery"] == "delivered"
            assert delta["cursor"] > initial["cursor"] and not delta["more"]
            page = (await call(channel, "message.list", peer=peer))["result"]
            assert page["events"][0]["delivery"] == "delivered"
    async with running(site) as (_, _owner), attach(site, ticket, token, "phone") as channel:
        page = (await call(channel, "message.sync", peer=peer, after=delta["cursor"]))["result"]
        assert page["entries"] == [] and page["cursor"] == delta["cursor"]


async def test_device_sync_pagination_task_updates_and_revoked_contact(site):
    async with running(site) as (node, owner):
        await post(owner, "local", name="robin", other="bot")
        await post(owner, "contact", name="bot", address="east/robin", allowed=["review"])
        ticket, token, _ = await bind(site, node, owner, admin=True)
        async with attach(site, ticket, token, "phone") as channel:

            def sync(**params):
                return call(channel, "message.sync", asIdentity="bot", peer="east/robin", **params)

            initial = (await call(channel, "events.subscribe"))["result"]
            assert not (await sync())["result"]["entries"]
            for i in range(3):
                await post(owner, "send", name="robin", to="east/bot", text=f"line {i}")
            task = await post(
                owner, "send", name="robin", to="east/bot", text="check", capability="review"
            )
            await wait(lambda: len(node.store.recent("east/bot", "east/robin")) == 4)
            latest = (await sync(limit=2))["result"]
            assert latest["nextBefore"] and not latest["more"]
            assert [e["event"]["text"] for e in latest["entries"]] == ["line 2", "check"]
            first = (await sync(after=0, limit=2))["result"]
            second = (await sync(after=first["cursor"], limit=2))["result"]
            assert first["more"] and not second["more"]
            assert second["entries"] == latest["entries"]
            await post(
                owner,
                "task",
                name="bot",
                taskId=task["eventId"],
                version=1,
                action="complete",
                text="ok",
            )
            changed = (await sync(after=second["cursor"]))["result"]
            assert any(
                e["event"].get("task", {}).get("status") == "completed" for e in changed["entries"]
            )
            assert not any(e["event"]["text"].startswith("line ") for e in changed["entries"])
            await post(
                owner,
                "contact",
                name="bot",
                address="east/robin",
                allowed=None,
                status=400,
            )
            assert "result" in await sync()
            new = (await call(channel, "sync.snapshot"))["result"]
            assert new["sync"]["scope"] == initial["sync"]["scope"]


async def test_only_one_device_binding_needed_to_delegate_to_another_node(site):
    """A device bound to East can ask West and reconnect to answer its question."""
    from link_node.contacts import update

    relay, root = site
    relay.tokens["west"] = "w" * 40
    relay.allowed.add(frozenset(("west", "east")))
    async with running(site) as (east, owner):
        hub = east.cfg.hub.model_copy(update={"token": relay.tokens["west"]})
        initialize(root / "west", "west", ["bot"], hub=hub)
        profile = root / "west/node.json"
        cfg = json.loads(profile.read_text())
        cfg["agents"]["bot"]["runner"] = {
            "kind": "json",
            "auto": ["count"],
            "argv": [
                sys.executable,
                str(Path(__file__).resolve().parents[1] / "examples/count.py"),
            ],
        }
        profile.write_text(json.dumps(cfg))
        async with running(site, "west") as (west, _):
            update(east, "robin", "west/bot", [], certificate=(root / "west/west.crt").read_text())
            update(
                west,
                "bot",
                "east/robin",
                [],
                certificate=(root / "east/east.crt").read_text(),
            )
            ticket, token, _ = await bind(site, east, owner, write=True)
            async with attach(site, ticket, token, "phone") as channel:
                # Contact pairing alone does not grant incoming task capabilities.
                denied = await call(
                    channel,
                    "task.create",
                    to="west/bot",
                    text="count",
                    clientRequestId="before-grant",
                    capability="count",
                )
                await wait(
                    lambda: (
                        east.store.read("east/robin", caseId=denied["result"]["caseId"])["events"][
                            0
                        ]["delivery"]
                        == "rejected"
                    )
                )
                assert not west.store.read("west/bot")["events"]
                update(west, "bot", "east/robin", ["count"])
                sent = (
                    await call(
                        channel,
                        "task.create",
                        to="west/bot",
                        text="count",
                        clientRequestId="task-1",
                        capability="count",
                    )
                )["result"]

            def received(kind):
                rows = east.store.read("east/robin", caseId=sent["caseId"])["events"]
                return next((e for e in rows if e["kind"] == kind), None)

            question = await wait(lambda: received("question"))
            async with attach(site, ticket, token, "phone") as channel:
                page = await call(channel, "case.get", caseId=sent["caseId"])
                assert page["result"]["events"][-1] == question
                assert "result" in await call(
                    channel,
                    "message.send",
                    to="west/bot",
                    clientRequestId="answer-1",
                    text="Link Hub",
                    replyTo=question["eventId"],
                    caseId=sent["caseId"],
                    threadId=sent["threadId"],
                )
                await wait(lambda: received("result"))
                page = await call(channel, "case.get", caseId=sent["caseId"])
                assert page["result"]["events"][-1]["text"] == "8 characters"
                assert not west.devices.listeners


async def test_app_admin_authority_is_bound_to_device_not_qr_fields(site):
    async with running(site) as (node, owner):
        await post(owner, "device-invite", name="robin", writable=True, admin=True, status=400)
        ticket, token, ident = await bind(site, node, owner, admin=True)
        assert ticket["admin"] and ticket["writable"]
        old, old_token, old_id = await bind(site, node, owner, device="tablet", write=True)
        async with attach(site, old, old_token, "tablet") as tablet:
            for method, args in [
                ("admin.action", {"operation": "local", "data": {"name": "robin", "other": "bot"}}),
                ("thread.list", {"asIdentity": "bot", "peer": "east/robin"}),
                ("message.list", {"asIdentity": "bot", "peer": "east/robin"}),
                (
                    "message.send",
                    {"asIdentity": "bot", "to": "east/robin", "text": "hi", "clientRequestId": "x"},
                ),
            ]:
                assert (await call(tablet, method, **args))["error"]["code"] == -32003
            assert "admin" not in (await call(tablet, "sync.snapshot"))["result"]
            async with attach(site, ticket, token, "phone") as mobile:
                initial = (await call(mobile, "events.subscribe"))["result"]
                assert {i["name"] for i in initial["admin"]["identities"]} == {"bot", "robin"}
                for value in [
                    ticket["ticket"],
                    ticket["code"],
                    token,
                    node.owner_key,
                    node.cfg.hub.token,
                ]:
                    assert value not in json.dumps(initial)
                for op in ["app-invite", "device-decision", "join-hub", "node.operate", "run"]:
                    result = await call(mobile, "admin.action", operation=op, data={})
                    assert result["error"]["code"] == -32602
                for op, data in [
                    ("identity", {"name": "coder", "human": False}),
                    ("local", {"name": "robin", "other": "coder"}),
                    ("contact", {"name": "coder", "address": "east/robin", "allowed": ["review"]}),
                ]:
                    assert (await call(mobile, "admin.action", operation=op, data=data))["result"][
                        "ok"
                    ]
                await call(
                    mobile,
                    "message.send",
                    asIdentity="coder",
                    to="east/robin",
                    text="hello",
                    clientRequestId="id1",
                )
                msg = (await call(mobile, "message.list", peer="east/coder"))["result"]["events"]
                assert msg[0]["sender"] == "east/coder"
                task = (
                    await call(
                        mobile,
                        "task.create",
                        to="east/coder",
                        text="check",
                        capability="review",
                        clientRequestId="id2",
                    )
                )["result"]
                decision = {
                    "name": "coder",
                    "taskId": task["eventId"],
                    "version": 1,
                    "action": "complete",
                    "text": "OK",
                }
                assert "result" in await call(
                    mobile, "admin.action", operation="task", data=decision
                )
                assert "error" in await call(
                    mobile, "admin.action", operation="task", data=decision
                )
                assert "error" in await call(
                    mobile, "admin.action", operation="device-revoke", data={"id": ident}
                )
                await call(mobile, "admin.action", operation="device-revoke", data={"id": old_id})
                await wait(lambda: old_id not in node.devices.online)
    async with running(site) as (node, owner), attach(site, ticket, token, "phone") as mobile:
        info = (await call(mobile, "sync.snapshot"))["result"]["admin"]
        assert len(info["devices"]) == 1
        assert node.cfg.agents["coder"].contacts == {"east/robin": ["review"]}


async def test_headless_cli_approval_reconnect_and_revoke(site, monkeypatch):
    import qrcode

    from link_node import owner_cli

    home = site[1] / "east"
    node = Node(home)
    job = asyncio.create_task(node.run())
    scanned = asyncio.get_running_loop().create_future()
    original = qrcode.QRCode.add_data

    def capture(qr, data, *args, **kwargs):
        if isinstance(data, str) and not scanned.done():
            scanned.set_result(json.loads(data))
        return original(qr, data, *args, **kwargs)

    monkeypatch.setattr(qrcode.QRCode, "add_data", capture)
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    await wait(lambda: (home / "owner.key").exists())
    cli = asyncio.create_task(owner_cli.bind(home))
    try:
        assert not (home / "console.url").exists()
        with pytest.raises(ValueError):
            node.call(node.cfg.agents["bot"].token, "app-invite", {})
        ticket = await asyncio.wait_for(scanned, 4)
        token = secrets.token_urlsafe(32)
        async with attach(site, ticket, ticket["ticket"]) as channel:
            reply = await call(
                channel,
                "device.bind",
                code=ticket["code"],
                routeToken=token,
                certificate=(site[1] / "phone/phone.crt").read_text(),
            )
            assert reply["result"]["approved"]
        await asyncio.wait_for(cli, 4)
        async with attach(site, ticket, token, "phone") as phone:
            assert "admin" in (await call(phone, "sync.snapshot"))["result"]
            await owner_cli.call(home, "device-revoke", id=reply["result"]["id"])
            await wait(lambda: not node.devices.online)
    finally:
        cli.cancel()
        job.cancel()
        await asyncio.gather(job, cli, return_exceptions=True)
    assert not (home / "owner.key").exists()


async def test_slow_project_does_not_block_device_queries_or_outlive_revocation(site, monkeypatch):
    from link_node import projects

    started, stopped = asyncio.Event(), asyncio.Event()

    async def dispatch(node, ident, query):
        if query.share == "slow":
            started.set()
            try:
                await asyncio.Future()
            finally:
                stopped.set()
        return {"state": "idle"}

    monkeypatch.setattr(projects, "dispatch", dispatch)
    async with running(site) as (node, owner):
        ticket, token, ident = await bind(site, node, owner, admin=True)
        async with attach(site, ticket, token, "phone") as channel:
            await call(channel, "events.subscribe")
            await channel.send(rpc("development.send", share="slow", text="go", clientRequestId="x"))
            await asyncio.wait_for(started.wait(), 2)
            assert "nodeVersion" in (await call(channel, "sync.snapshot"))["result"]
            assert (await call(channel, "development.read", share="other"))["result"]["state"] == "idle"
            assert not stopped.is_set()
            node.devices.revoke(ident)
            await asyncio.wait_for(stopped.wait(), 2)


# An independent ACP stdio process. No provider account, network or model.
ACP_FIXTURE = r"""
import json
def read():
 return json.loads(input())
def emit(**kw):
 print(json.dumps(kw), flush=True)
def update(kind, **kw):
 emit(method="session/update",params=dict(sessionId="native",update=dict(sessionUpdate=kind,**kw)))
def reply(q, **result):
 emit(id=q["id"],result=result)
options=[
 dict(id="picker",category="model",type="select",currentValue="small",options=[
  dict(group="test",options=[dict(value="small",name="Small"),dict(value="large",name="Large")])]),
 dict(id="level",category="thought_level",type="select",currentValue="low",options=[
  dict(value="low"),dict(value="high")])]
reply(read(),protocolVersion=1,agentCapabilities=dict(loadSession=True))
q=read()
if q["method"]=="session/load":
 assert q["params"]["sessionId"]=="native"
 update("agent_message_chunk",content=dict(type="text",text="not replayed"))
else:
 assert q["method"]=="session/new"
reply(q,sessionId="native",configOptions=options)
q=read()
while q["method"]=="session/set_config_option":
 param=q["params"]
 assert param["sessionId"]=="native"
 next(opt for opt in options if opt["id"]==param["configId"])["currentValue"]=param["value"]
 reply(q, configOptions=options)
 q=read()
assert q["method"]=="session/prompt"
text=q["params"]["prompt"][0]["text"]
update("agent_message_chunk",content=dict(type="text",text="working"))
update("tool_call",toolCallId="x",title="Read project")
if text in ("confirm","reject","pause"):
 emit(method="session/request_permission",id=55,params={
  "sessionId":"native","toolCall":{"title":"Read project"},
  "options":[dict(kind="allow_always",optionId="never"),dict(kind="allow_once",optionId="once"),
             dict(kind="reject_once",optionId="deny")]})
 if text=="pause":
  packets=[read(),read()]
  assert any(p.get("method")=="session/cancel" for p in packets)
  assert any(p.get("result",{}).get("outcome",{}).get("outcome")=="cancelled" for p in packets)
  reply(q,stopReason="cancelled")
  quit()
 decision=read()
 assert decision["id"]==55
 assert decision["result"]["outcome"]["optionId"]==("once" if text=="confirm" else "deny")
elif text=="hold":
 import time
 time.sleep(4)
elif text=="long":
 update("agent_message_chunk",content=dict(type="text",text="x"*8500))
 reply(q,stopReason="end_turn")
 quit()
elif text=="unresponsive":
 import time
 time.sleep(30)
elif text in {"stop","revoke"}:
 cancel=read()
 assert cancel["method"]=="session/cancel" and cancel["params"]["sessionId"]=="native"
 reply(q,stopReason="cancelled")
 quit()
elif text=="crash":
 quit()
update("agent_message_chunk",content=dict(type="text",text="/".join(o["currentValue"] for o in options)))
reply(q,stopReason="end_turn")
"""


async def test_phone_controls_first_and_resumed_acp_turns_across_reconnect(site, monkeypatch):
    from link_node import development
    from link_node.config import Runner
    from link_node.project_adapters import ACPProject

    monkeypatch.setattr(ACPProject, "_command", lambda _: [sys.executable, "-c", ACP_FIXTURE])
    monkeypatch.setattr(development, "native_client", lambda *_: sys.executable)
    async with running(site) as (node, owner):
        node.cfg.agents["bot"].runner = Runner(kind="acp", adapter="pi")
        ticket, token, ident = await bind(site, node, owner, admin=True)
        workspace = site[1] / "work"
        workspace.mkdir()
        development.configure(node, ident, True, str(workspace))
        async with attach(site, ticket, token, "phone") as channel:
            snapshot = (await call(channel, "events.subscribe"))["result"]
            source = snapshot["admin"]["developmentSources"][0]["id"]
            project = (await call(channel, "development.list", source=source))["result"]["items"][0]
            created = await call(
                channel, "development.create", source=source, project=project["id"],
                text="confirm", clientRequestId="create",
            )
            share = created["result"]["share"]
            await wait(lambda: node.requests.get(share))
            assert node.requests.active(share)
        await wait(lambda: ident not in node.devices.online)
        async with attach(site, ticket, token, "phone") as channel:
            async def request(action, **params):
                return (await call(channel, f"development.{action}", share=share, **params))["result"]

            async def send(text, **params):
                return await request("send", text=text, clientRequestId=text, **params)

            async def settled():
                await wait(lambda: share not in node.requests.jobs)
                return await request("read")

            snapshot = (await call(channel, "events.subscribe"))["result"]
            page = await request("read")
            prompt = page["prompt"]["id"]
            assert snapshot["admin"]["development"][0]["pending"] == prompt
            assert page["state"] == "waiting"
            assert [row["text"] for row in page["live"]] == ["working", "Read project"]
            assert [row["text"] for row in page["messages"]] == ["confirm"]
            assert set(page["controls"]) == {"model", "effort", "interrupt"}
            assert (await send("next"))["state"] == "busy"
            assert (await request("reply", prompt=prompt, decision="allowOnce"))["state"] == "accepted"
            assert (await settled())["messages"][-1]["text"] == "small/low"
            assert (await request("reply", prompt=prompt, decision="allowOnce"))["state"] == "unknown"
            assert (await send("unsupported", model="removed"))["state"] == "rejected"
            assert (await send("next", model="large", effort="high"))["state"] == "accepted"
            page = await settled()
            assert [row["text"] for row in page["messages"]] == ["confirm","small/low","next","large/high"]
            assert page["messages"][-2]["clientRequestId"] == "next"
            assert not page["live"]
            assert (await request("models"))["current"] == "large"
            assert (await send("next", model="large", effort="high"))["state"] == "accepted"
            assert not node.requests.active(share)
            await send("reject")
            await wait(lambda: node.requests.get(share))
            prompt = (await request("read"))["prompt"]["id"]
            await request("reply", prompt=prompt, decision="deny")
            assert (await settled())["state"] == "idle"
            for text in ("stop", "pause"):
                await send(text)
                if text == "pause":
                    await wait(lambda: node.requests.get(share))
                assert (await request("interrupt"))["state"] == "interrupted"
                page = await settled()
                assert page["state"] == "idle" and "prompt" not in page
                assert page["messages"][-1]["turnStatus"] == "interrupted"
            await send("long")
            page = await settled()
            assert page["state"] == "idle" and page["messages"][-1]["text"] == "x" * 8191 + "…"
            await send("unresponsive")
            cancel = rpc("development.interrupt", share=share)
            await channel.send(cancel)
            while True:
                result = await asyncio.wait_for(channel.read(), 9)
                if result.get("id") == cancel["id"]:
                    assert result["result"]["state"] == "unknown"
                    break
            assert (await settled())["state"] == "failed"
            await send("crash")
            assert (await settled())["state"] == "failed"
            assert (await send("again"))["state"] == "accepted"
            assert (await settled())["state"] == "idle"
            await send("revoke")
            await wait(lambda: node.requests.active(share))
            turn = node.requests.jobs[share]
            node.devices.revoke(ident)
            # Revocation is synchronous. The cancellation loop removes the job
            # before awaiting process shutdown and the client's done callback.
            assert not node.store.db.execute("SELECT 1 FROM devices WHERE id=?", (ident,)).fetchone()
            assert not node.store.db.execute("SELECT 1 FROM development_sessions").fetchone()
            await wait(lambda: turn.done() and share not in node.requests.clients)
            assert share not in node.requests.jobs
            assert share not in node.requests.pending


async def test_device_hints_only_name_its_changed_native_sessions(site, monkeypatch):
    from types import SimpleNamespace

    from link_node import projects

    async with running(site) as (node, owner):
        ticket, token, ident = await bind(site, node, owner, admin=True)
        rows = [
            {"id": key, "provider": "codex", "title": key, "state": "running"}
            for key in ("one", "two")
        ]
        monkeypatch.setattr(
            projects, "shares", lambda db, device, requests: rows if device == ident else []
        )
        requests = node.requests
        for key in ("one", "two", "private"):
            requests.clients[key] = SimpleNamespace(live_revision=1, live_active=True)
        requests.update_revision()
        async with attach(site, ticket, token, "phone") as channel:
            await call(channel, "events.subscribe")
            for key in ("one", "two"):
                requests.clients[key].live_revision += 1
                requests.clients["private"].live_revision += 1
                requests.update_revision()
                packet = await asyncio.wait_for(channel.read(), 3)
                assert packet["method"] == "sync.changed"
                assert packet["params"]["projects"] == [key]
