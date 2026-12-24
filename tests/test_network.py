import asyncio
import json
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from examples.demo import call, client
from link_hub.__main__ import Relay
from link_node.__main__ import Node
from link_node.config import Config, Direct, Hub, initialize
from link_node.store import Store
from link_node.transport import link


async def until(check):
    async def poll():
        while not check():
            await asyncio.sleep(0.03)

    await asyncio.wait_for(poll(), 8)


@pytest.fixture
def homes(tmp_path):
    for name in ["east", "west", "localhost"]:
        initialize(tmp_path / name, name, ["user"])
    for a, b in [("east", "west"), ("west", "east")]:
        shutil.copyfile(tmp_path / b / f"{b}.crt", tmp_path / a / "peers" / f"{b}.crt")
    return tmp_path


def test_direct_defaults_follow_contacts_and_respect_explicit_policy(homes):
    cfg = Config.model_validate_json((homes / "east/node.json").read_text())
    assert cfg.routing.stun is None and not cfg.direct_peers
    cfg.hub = Hub(url="wss://relay.example.org/link", token="z" * 40)
    cfg.agents["user"].contacts = {"west/user": [], "east/user": []}
    assert cfg.direct_peers == {"west"} and cfg.routing.devices
    assert cfg.routing.stun == "stun:stun.cloudflare.com:3478"
    cfg.direct = Direct(peers=[], devices=False)
    assert not cfg.direct_peers and not cfg.routing.devices and cfg.routing.stun is None
    cfg.direct = Direct(peers=["west"])
    assert cfg.direct_peers == {"west"} and cfg.routing.stun is None
    cfg.agents["user"].contacts.clear()
    assert not cfg.direct_peers


@asynccontextmanager
async def pair(root, port, paths=None, direct_nodes=()):
    sessions = []
    nodes = {}
    for a, b in [("east", "west"), ("west", "east")]:
        home = root / a
        cfg = Config.model_validate_json((home / "node.json").read_text())
        cfg.hub = Hub(
            url=f"wss://localhost:{port}/link",
            token=a * 10,
            ca=str(root / "localhost" / "localhost.crt"),
        )
        cfg.agents["user"].contacts = {b + "/user": ["review"]}
        if a not in direct_nodes:
            cfg.direct = Direct(peers=[])
        db = Store(home / "db", cfg)
        online = set()
        nodes[a] = (db, online)
        sessions.append(asyncio.create_task(link(db, home, b, online, paths)))
    try:
        yield nodes["east"], nodes["west"]
    finally:
        for s in sessions:
            s.cancel()
        await asyncio.gather(*sessions, return_exceptions=True)
        for db, _ in nodes.values():
            db.db.close()


def start(root, port=0, record=None):
    class ObserveRelay(ServerConnection):
        async def send(self, message, **kw):
            if record is not None:
                record.append(message)
            return await super().send(message, **kw)

    relay = Relay({n: n * 10 for n in ["east", "west"]}, [["east", "west"]])
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(root / "localhost" / "localhost.crt", root / "localhost" / "node.key")
    return serve(
        relay.handle,
        "127.0.0.1",
        port,
        ssl=tls,
        compression=None,
        create_connection=ObserveRelay,
        close_timeout=1,
    )


async def test_duplex_encryption_and_relay_restart(homes):
    records = []
    async with start(homes, record=records) as server:
        port = server.sockets[0].getsockname()[1]
        async with pair(homes, port) as ((east, eo), (west, wo)):
            await until(lambda: eo and wo)
            east.send("east/user", "west/user", "east secret marker", "message")
            west.send("west/user", "east/user", "west secret marker", "message")
            await until(lambda: not east.pending("west") and not west.pending("east"))
            assert east.read("east/user")["events"][0]["text"] == "west secret marker"
            assert west.read("west/user")["events"][0]["text"] == "east secret marker"
            assert records and all(b"secret marker" not in frame for frame in records)
            server.close()
            await server.wait_closed()
            await until(lambda: not eo and not wo)
            east.send("east/user", "west/user", "offline", "message")
            assert east.pending("west")
            async with start(homes, port):
                await until(lambda: not east.pending("west"))
                assert [e["text"] for e in west.read("west/user")["events"]] == [
                    "east secret marker",
                    "offline",
                ]
                bad = east.send(
                    "east/user", "west/user", "denied", "request_task", capability="deploy"
                )
                await until(lambda: not east.pending("west"))
                timeline = east.read("east/user", threadId=bad["threadId"])["events"]
                assert [e["delivery"] for e in timeline if e["eventId"] == bad["eventId"]] == [
                    "rejected"
                ]
                assert len(west.read("west/user")["events"]) == 2


async def test_wrong_peer_certificate_cannot_receive(homes, caplog):
    shutil.copyfile(homes / "localhost" / "localhost.crt", homes / "east" / "peers" / "west.crt")
    async with (
        start(homes) as server,
        pair(homes, server.sockets[0].getsockname()[1]) as ((east, eo), (west, wo)),
    ):
        east.send("east/user", "west/user", "must never arrive", "message")
        await until(lambda: "SSLCertVerificationError" in caplog.text)
        assert not eo and not wo
        assert east.pending("west") and not west.read("west/user")["events"]


@pytest.fixture
def direct(monkeypatch):
    from link_node import direct

    monkeypatch.setattr("aioice.ice.get_host_addresses", lambda **_: ["127.0.0.1"])
    return direct


@pytest.mark.parametrize("stun", [None, "stun:stun.example.org:3478"])
async def test_direct_only_uses_explicit_ice_servers(direct, monkeypatch, stun):
    configs = []
    create = direct.RTCPeerConnection

    def capture(config):
        configs.append(config)
        return create(config)

    monkeypatch.setattr(direct, "RTCPeerConnection", capture)
    pipe = direct.Pipe(Direct(peers=["west"], stun=stun).stun)
    try:
        servers = configs[0].iceServers
        assert servers is not None  # None would select aiortc's default public STUN.
        assert [s.urls for s in servers] == ([stun] if stun else [])
    finally:
        await pipe.pc.close()


@pytest.mark.parametrize("url", ["", "turn:relay.example.org:3478", "stun:host:65536"])
def test_direct_rejects_invalid_stun(url):
    with pytest.raises(ValueError, match="expected stun:host:port"):
        Direct(peers=["west"], stun=url)


async def test_direct_survives_hub_shutdown(homes, direct):
    paths = {}
    async with (
        start(homes) as server,
        pair(homes, server.sockets[0].getsockname()[1], paths, ("east", "west")) as (
            (east, eo),
            (west, wo),
        ),
    ):
        await until(lambda: paths == {"east": "direct", "west": "direct"})
        server.close()
        await server.wait_closed()
        east.send("east/user", "west/user", "first", "message")
        west.send("west/user", "east/user", "second", "message")
        await until(lambda: east.read("east/user")["events"] and west.read("west/user")["events"])
        assert eo and wo and paths == {"east": "direct", "west": "direct"}
        assert west.read("west/user")["events"][0]["text"] == "first"
        assert east.read("east/user")["events"][0]["text"] == "second"
    assert not paths


async def test_direct_requires_both_peers_to_opt_in(homes, direct, monkeypatch):
    paths = {}

    def forbidden(*args):
        pytest.fail("unexpected ICE attempt")

    monkeypatch.setattr(direct, "Pipe", forbidden)
    async with (
        start(homes) as server,
        pair(homes, server.sockets[0].getsockname()[1], paths, ("east",)) as (
            (east, eo),
            (west, wo),
        ),
    ):
        await until(lambda: eo and wo)
        east.send("east/user", "west/user", "relay only", "message")
        await until(lambda: west.read("west/user")["events"])
        assert paths == {"east": "relay", "west": "relay"}


async def test_lost_direct_receipt_retries_once_via_relay(homes, direct, monkeypatch):
    from link_node import resume
    from link_node.transport import Channel

    paths = {}
    down = asyncio.Event()
    original_send = Channel.send
    original_negotiate = direct.Pipe.negotiate
    retries = []

    async def unavailable(*args):
        retries.append("direct")
        raise OSError("UDP unavailable on the previous port")

    async def negotiate(pipe, *args):
        if down.is_set():
            raise OSError("UDP unavailable")
        return await original_negotiate(pipe, *args)

    async def send(channel, message):
        if isinstance(channel.ws, direct.Pipe) and "result" in message and not down.is_set():
            down.set()
            await channel.ws.pc.close()
            raise ConnectionError("receipt lost after commit")
        await original_send(channel, message)

    monkeypatch.setattr(Channel, "send", send)
    monkeypatch.setattr(direct.Pipe, "negotiate", negotiate)
    monkeypatch.setattr(resume.FixedUDP, "open", unavailable)
    monkeypatch.setattr(direct, "RETRY", 0.25)
    async with (
        start(homes) as server,
        pair(homes, server.sockets[0].getsockname()[1], paths, ("east", "west")) as (
            (east, _),
            (west, _),
        ),
    ):
        await until(lambda: paths == {"east": "direct", "west": "direct"})
        task = east.send("east/user", "west/user", "once", "request_task", capability="review")

        def delivered():
            events = east.read("east/user", caseId=task["caseId"])["events"]
            return events[0]["delivery"] == "delivered"

        await until(lambda: down.is_set() and delivered())
        assert len(retries) >= 2
        assert paths == {"east": "relay", "west": "relay"}
        assert [e["eventId"] for e in west.read("west/user")["events"]] == [task["eventId"]]
        down.clear()
        await until(lambda: paths == {"east": "direct", "west": "direct"})


async def test_direct_reconnect_without_hub_or_ice_then_restart(homes, direct, monkeypatch):
    from link_node import resume, transport

    paths, calls, pipes = {}, [], []
    active = {"east": "direct", "west": "direct"}
    original = transport.authenticate

    async def observe(stream, *args, **kwargs):
        channel = await original(stream, *args, **kwargs)
        if isinstance(stream, direct.DataPipe):
            pipes.append(stream)
        return channel

    def forbidden(*args, **kwargs):
        calls.append("hub or fresh ICE")
        raise OSError("unavailable")

    monkeypatch.setattr(transport, "authenticate", observe)
    async with start(homes) as server:
        port = server.sockets[0].getsockname()[1]
        async with pair(homes, port, paths, ("east", "west")) as ((east, _), (west, _)):
            await until(lambda: paths == active)
            assert len(pipes) == 2
            server.close()
            await server.wait_closed()
            monkeypatch.setattr(transport, "connect_hub", forbidden)
            monkeypatch.setattr(direct.Pipe, "negotiate", forbidden)
            await pipes[0].pc.close()
            await until(lambda: len(pipes) == 4 and paths == active)
            assert isinstance(pipes[-1], resume.ReconnectedPipe)
            east.send("east/user", "west/user", "retry", "message")
            await until(lambda: not east.pending("west"))
            assert west.read("west/user")["events"][0]["text"] == "retry"
            await pipes[-1].dtls.stop()
            await until(lambda: len(pipes) == 6 and paths == active)
            assert not calls
    assert not paths
    # A new store and new peer loops must use the durable path, not a live channel.
    async with pair(homes, port, paths, ("east", "west")) as ((east, _), (west, _)):
        await until(lambda: paths == active)
        west.send("west/user", "east/user", "restarted", "message")
        await until(lambda: not west.pending("east"))
        assert east.read("east/user")["events"][0]["text"] == "restarted"
        assert not calls


async def test_direct_first_even_with_hub_available(homes, direct, monkeypatch):
    from link_node import transport

    paths, hubs = {}, []
    original = transport.connect_hub

    def track(*args):
        hubs.append(args[1])
        return original(*args)

    monkeypatch.setattr(transport, "connect_hub", track)
    async with start(homes) as server:
        port = server.sockets[0].getsockname()[1]
        async with pair(homes, port, paths, ("east", "west")):
            await until(lambda: paths == {"east": "direct", "west": "direct"})
            assert sorted(hubs) == ["east", "west"]
        hubs.clear()
        async with pair(homes, port, paths, ("east", "west")):
            await until(lambda: paths == {"east": "direct", "west": "direct"})
            assert not hubs


async def test_direct_retry_receives_when_peer_binds_later(direct):
    from link_node.resume import FixedUDP

    # The first probe reaches a closed port, as when one peer reconnects first.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as reserve:
        reserve.bind(("127.0.0.1", 0))
        dst = reserve.getsockname()
    early = FixedUDP(True)
    await early.open(("127.0.0.1", 0), dst)
    try:
        await asyncio.sleep(0.1)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as late:
            late.bind(dst)
            late.sendto(b"\x16test", early.transport.get_extra_info("sockname"))
            assert await asyncio.wait_for(early._recv(), 2) == b"\x16test"
    finally:
        early.transport.close()


async def test_direct_retry_detects_idle_udp_loss(homes, direct, monkeypatch):
    from link_node import resume

    paths, sockets = {}, []
    active = {"east": "direct", "west": "direct"}
    original = resume.FixedUDP.open

    async def observe(sock, *args):
        sockets.append(sock)
        await original(sock, *args)

    monkeypatch.setattr(resume.FixedUDP, "open", observe)
    monkeypatch.setattr(resume, "HEARTBEAT", 0.1)
    async with start(homes) as server:
        port = server.sockets[0].getsockname()[1]
        async with pair(homes, port, paths, ("east", "west")):
            await until(lambda: paths == active)
    async with pair(homes, port, paths, ("east", "west")) as ((east, _), (west, _)):
        await until(lambda: paths == active)
        await asyncio.sleep(0.5)
        assert len(sockets) == 2 and paths == active
        for sock in sockets:
            monkeypatch.setattr(sock, "datagram_received", lambda *_: None)
        await until(lambda: len(sockets) == 4 and paths == active)
        east.send("east/user", "west/user", "recovered", "message")
        await until(lambda: not east.pending("west"))
        assert west.read("west/user")["events"][0]["text"] == "recovered"


async def test_peer_disabling_direct_clears_both_paths(homes, direct, monkeypatch):
    from link_node import resume

    paths = {}
    async with start(homes) as server:
        port = server.sockets[0].getsockname()[1]
        async with pair(homes, port, paths, ("east", "west")):
            await until(lambda: paths == {"east": "direct", "west": "direct"})
        monkeypatch.setattr(resume, "TIMEOUT", 0.2)
        async with pair(homes, port, paths, ("east",)) as ((east, _), (west, _)):
            await until(lambda: paths == {"east": "relay", "west": "relay"})
            for store in (east, west):
                assert not store.db.execute("SELECT * FROM direct_paths").fetchall()


@pytest.mark.parametrize("failure", ["timeout", "wrong_certificate"])
async def test_cached_path_failure_restores_relay_then_ice(homes, direct, monkeypatch, failure):
    from link_node import resume, transport

    paths, attempts = {}, []
    direct_paths = {"east": "direct", "west": "direct"}
    original_hub = transport.connect_hub
    original_negotiate = direct.Pipe.negotiate
    original_open = resume.FixedUDP.open
    allow_ice = asyncio.Event()

    async def wait_ice(pipe, *args):
        await allow_ice.wait()
        return await original_negotiate(pipe, *args)

    def track_hub(cfg, peer):
        attempts.append("hub")
        return original_hub(cfg, peer)

    async def retry(*args):
        attempts.append("retry")
        if failure == "timeout":
            await asyncio.Future()
        await original_open(*args)

    async with start(homes) as server:
        port = server.sockets[0].getsockname()[1]
        async with pair(homes, port, paths, ("east", "west")):
            await until(lambda: paths == direct_paths)
        if failure == "timeout":
            monkeypatch.setattr(resume, "TIMEOUT", 0.2)
        else:
            # A different endpoint answers at the remembered address.
            generate = resume.RTCCertificate.generateCertificate
            monkeypatch.setattr(resume, "RTCCertificate", lambda **_: generate())
        monkeypatch.setattr(resume.FixedUDP, "open", retry)
        monkeypatch.setattr(transport, "connect_hub", track_hub)
        monkeypatch.setattr(direct.Pipe, "negotiate", wait_ice)
        async with pair(homes, port, paths, ("east", "west")) as ((east, _), (west, _)):
            await until(lambda: paths == {"east": "relay", "west": "relay"})
            assert attempts == ["retry", "retry", "hub", "hub"]
            east.send("east/user", "west/user", "via relay", "message")
            await until(lambda: not east.pending("west"))
            assert west.read("west/user")["events"][0]["text"] == "via relay"
            allow_ice.set()
            await until(lambda: paths == direct_paths)


@pytest.mark.parametrize("change", ["policy", "expired", "local_pin", "remote_pin"])
async def test_unusable_path_does_not_send_udp(homes, direct, monkeypatch, change):
    from link_node import resume

    paths = {}
    async with start(homes) as server:
        port = server.sockets[0].getsockname()[1]
        async with pair(homes, port, paths, ("east", "west")) as ((east, _), _):
            await until(lambda: paths == {"east": "direct", "west": "direct"})
            assert east.db.execute("SELECT count(*) FROM direct_paths").fetchone()[0] == 1
            if change == "expired":
                with east.db:
                    east.db.execute("UPDATE direct_paths SET verified=0")
            cfg = east.cfg
    if change == "policy":
        cfg.direct = Direct(peers=[])
    elif change in {"local_pin", "remote_pin"}:
        path = "east.crt" if change == "local_pin" else "peers/west.crt"
        shutil.copyfile(homes / "localhost/localhost.crt", homes / "east" / path)

    def unexpected(*args):
        pytest.fail("an expired or unauthorized path must not send UDP")

    monkeypatch.setattr(resume.FixedUDP, "open", unexpected)
    reloaded = Store(homes / "east/db", cfg)
    try:
        assert await resume.reconnect(reloaded, homes / "east", "west", unexpected) is None
        assert not reloaded.db.execute("SELECT * FROM direct_paths").fetchall()
    finally:
        reloaded.db.close()


@pytest.mark.parametrize(
    "path,token",
    [
        ("east/west", None),
        ("east/west", "bad"),
        ("east/west", "west" * 10),
        ("east/unknown", "east" * 10),
        ("east/north", "east" * 10),
    ],
)
async def test_hub_rejects_invalid_routes(path, token):
    relay = Relay({name: name * 10 for name in ("east", "west", "north")}, [["east", "west"]])
    async with serve(relay.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        async with connect(
            f"ws://127.0.0.1:{port}/link/{path}",
            proxy=None,
            additional_headers={"Authorization": "Bearer " + token} if token else {},
        ) as ws:
            with pytest.raises(ConnectionClosed):
                await ws.recv()
            assert ws.close_code == 1008 and not relay.sockets


async def test_duplicate_hub_connection_preserves_authenticated_pair():
    relay = Relay({name: name * 10 for name in ("east", "west")}, [["east", "west"]])
    async with serve(relay.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]

        def join(source, peer):
            return connect(
                f"ws://127.0.0.1:{port}/link/{source}/{peer}",
                proxy=None,
                additional_headers={"Authorization": "Bearer " + source * 10},
            )

        async with join("east", "west") as east, join("west", "east") as west:
            async with join("east", "west") as duplicate:
                with pytest.raises(ConnectionClosed):
                    await duplicate.recv()
                assert duplicate.close_code == 1008
            await east.send(b"test")
            assert await asyncio.wait_for(west.recv(), 2) == b"test"


def test_real_stdio_processes():
    result = subprocess.run(
        [sys.executable, "examples/demo.py"],
        check=False,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert result.returncode == 0, result.stderr
    assert "PASS: both directions" in result.stdout


async def test_local_foreground_exit_and_background_handoff():
    # No relay, network, shared model history or model credentials.
    with tempfile.TemporaryDirectory() as root:
        home = Path(root) / "lab"
        initialize(home, "lab", ["requester", "reviewer"])
        config = home / "node.json"
        cfg = json.loads(config.read_text())
        requester = cfg["agents"]["requester"]
        requester["contacts"] = {"lab/reviewer": []}
        reviewer = cfg["agents"]["reviewer"]
        reviewer["contacts"] = {"lab/requester": ["check"]}
        reviewer["runner"] = {
            "kind": "json",
            "auto": ["check"],
            "onRequest": False,
            "argv": [
                sys.executable,
                "-c",
                """import json,sys
from pathlib import Path
import time
data = json.load(sys.stdin)
assert data["checkpoint"] == "checked 1 of 2, source v2"
assert data["history"] == [] and "unrelated" not in json.dumps(data)
while not (Path.home() / "resume").exists():
    time.sleep(0.02)
print(json.dumps({"text":"checked 2 of 2"}))
""",
            ],
        }
        config.write_text(json.dumps(cfg))
        node = Node(home)
        server = asyncio.create_task(node.run())
        try:
            await until(lambda: (home / "node.sock").exists())
            sent = node.call(
                requester["token"],
                "request_task",
                {"to": "lab/reviewer", "capability": "check", "text": "verify two items"},
            )
            task_id = sent["eventId"]
            for text, case in [("unrelated", "elsewhere"), ("source v2", sent["caseId"])]:
                node.call(
                    requester["token"],
                    "send_message",
                    {
                        "to": "lab/reviewer",
                        "kind": "evidence",
                        "text": text,
                        "threadId": sent["threadId"],
                        "caseId": case,
                    },
                )
            async with client(home.parent, "lab", agent="reviewer") as ide:
                claim = await call(ide, "claim_task", taskId=task_id, expectedVersion=1)
                case = await call(ide, "get_case", caseId=sent["caseId"])
                (evidence,) = [e["text"] for e in case["events"] if e["kind"] == "evidence"]
                assert evidence == "source v2"
                await call(
                    ide,
                    "handoff_task",
                    taskId=task_id,
                    claim=claim["claim"],
                    checkpoint=f"checked 1 of 2, {evidence}",
                    background=True,
                )
            work = home / "work" / "reviewer" / task_id
            await until(work.is_dir)
            (work / "resume").touch()

            def inbox():
                return node.call(requester["token"], "read_inbox", {})["events"]

            await until(lambda: inbox()[-1]["kind"] == "result")
            assert inbox()[-1]["text"] == "checked 2 of 2"
            assert "checked 1 of 2" not in json.dumps(inbox())
            async with client(home.parent, "lab", agent="reviewer") as ide:
                case = await call(ide, "get_case", caseId=sent["caseId"])
                assert case["events"][0]["task"]["status"] == "completed"
        finally:
            server.cancel()
            await asyncio.gather(server, return_exceptions=True)
