"""One active exchange per peer over a relay or an authenticated direct channel."""

import asyncio
import base64
import json
import logging
import random
import secrets
import ssl
from pathlib import Path

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedOK, WebSocketException

from . import _protocol as rpc
from ._protocol import LIMIT
from ._protocol import NODE_PROFILE as PROFILE
from .events import Event
from .store import Store

log = logging.getLogger(__name__)


class DirectConnect(connect):
    def process_redirect(self, exc):
        # Never forward relay credentials to a redirected URL.
        return exc


class PeerRPC:
    """Small request queue multiplexed onto the authenticated peer channel."""

    def __init__(self):
        self.queue = asyncio.Queue()
        self.pending = {}
        self.closed = None

    async def call(self, method, params):
        if self.closed:
            raise ConnectionError("peer channel unavailable")
        ident = "a" + secrets.token_hex(12)
        future = asyncio.get_running_loop().create_future()
        self.pending[ident] = future
        await self.queue.put(
            {"jsonrpc": rpc.RPC_VERSION, "id": ident, "method": method, "params": params}
        )
        try:
            return await future
        finally:
            self.pending.pop(ident, None)

    def resolve(self, packet):
        future = self.pending.get(packet.get("id"))
        if not future:
            return False
        if "error" in packet:
            future.set_exception(ValueError(packet["error"].get("message", "peer request failed")))
        else:
            future.set_result(packet.get("result", {}))
        return True

    def fail(self, exc):
        self.closed = exc
        for future in self.pending.values():
            if not future.done():
                future.set_exception(exc)
        self.pending.clear()


class TLSStream:
    """Length-bounded JSON lines inside TLS over a binary transport."""

    def __init__(self, ws, ctx, *, server, pin=None, peer=None):
        self.ws = ws
        self.pin = pin
        self.inbox, self.outbox = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.tls = ctx.wrap_bio(
            self.inbox, self.outbox, server_side=server, server_hostname=None if server else peer
        )
        self.buffer = bytearray()
        self.sending = asyncio.Lock()

    async def flush(self):
        while self.outbox.pending:
            await self.ws.send(self.outbox.read(65536))

    async def feed(self):
        await self.flush()
        data = await self.ws.recv()
        if not isinstance(data, bytes) or not data:
            raise ValueError("invalid TLS frame")
        self.inbox.write(data)

    async def handshake(self):
        while True:
            try:
                self.tls.do_handshake()
                break
            except ssl.SSLWantReadError:
                await self.feed()
        if self.pin is not None and self.tls.getpeercert(binary_form=True) != self.pin:
            raise ValueError("unexpected peer certificate")
        await self.flush()

    async def send(self, message):
        data = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
        if len(data) > LIMIT:
            raise ValueError("oversized message")
        async with self.sending:
            self.tls.write(data)
            await self.flush()

    async def read(self):
        while b"\n" not in self.buffer:
            try:
                part = self.tls.read(16384)
                if not part:
                    raise EOFError()
                self.buffer.extend(part)
                if len(self.buffer) > LIMIT:
                    raise ValueError("oversized message")
            except ssl.SSLWantReadError:
                await self.feed()
        line, _, self.buffer = self.buffer.partition(b"\n")
        value = json.loads(line)
        if not isinstance(value, dict):
            raise TypeError("invalid message")
        return value


class Channel(TLSStream):
    """Run the same pinned TLS session over WebSocket or WebRTC binary frames."""

    def __init__(self, ws, home: Path, local: str, peer: str, *, upgrade=None):
        server = local < peer
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        if upgrade:
            ctx.set_alpn_protocols([upgrade])
        ctx.load_cert_chain(home / f"{local}.crt", home / "node.key")
        trusted = (home / "peers" / f"{peer}.crt").read_text()
        pin = ssl.PEM_cert_to_DER_cert(trusted)
        ctx.load_verify_locations(cadata=trusted)
        ctx.verify_mode = ssl.CERT_REQUIRED
        super().__init__(ws, ctx, server=server, pin=pin, peer=peer)


def request(e: Event):
    data = e.model_dump(exclude_none=True)
    data["from"] = data.pop("sender")
    data["schema"] = PROFILE
    return {
        "jsonrpc": rpc.RPC_VERSION,
        "method": rpc.SEND_MESSAGE,
        "id": e.eventId,
        "params": {
            "message": {"messageId": e.eventId, "role": "ROLE_USER", "parts": [{"data": data}]},
            "configuration": {"returnImmediately": True},
        },
    }


def accept(store: Store, peer: str, packet):
    """Acknowledge only after the transaction has committed."""
    ident = packet["id"]
    response = {"jsonrpc": rpc.RPC_VERSION, "id": ident}
    try:
        body = packet["params"]["message"]
        data = dict(body["parts"][0]["data"])
        if data.pop("schema") != PROFILE:
            raise ValueError("unknown extension")
        data["sender"] = data.pop("from")
        event = Event.model_validate(data)
        if (
            event.sender.split("/")[0] != peer
            or event.eventId != ident
            or body["messageId"] != ident
        ):
            raise ValueError("identity mismatch")
        store.receive(event)
    except (ValueError, KeyError, IndexError, TypeError):
        return response | {"error": rpc.INVALID_EVENT.copy()}
    receipt = {"schema": PROFILE, "received": ident, "recipient": event.to}
    if event.kind == "request_task":
        task = store.task(event.to, event.eventId)
        result = {
            "task": {
                "id": ident,
                "contextId": event.threadId,
                "status": {"state": rpc.TASK_STATES[task["status"]]},
                "metadata": receipt,
            }
        }
    else:
        result = {
            "message": {
                "role": "ROLE_AGENT",
                "messageId": "ack-" + ident,
                "parts": [{"data": receipt}],
            }
        }
    return response | {"result": result}


def accept_attachment(store: Store, peer: str, packet):
    ident = packet.get("id")
    try:
        query = rpc.AttachmentRead.model_validate(packet.get("params", {}))
        chunk = store.attachments.read_for_peer(peer, query.id, query.offset, query.limit)
        result = chunk | {"data": base64.b64encode(chunk.pop("data")).decode("ascii")}
        return {"jsonrpc": rpc.RPC_VERSION, "id": ident, "result": result}
    except (ValueError, TypeError, KeyError):
        return {"jsonrpc": rpc.RPC_VERSION, "id": ident, "error": rpc.INVALID_EVENT.copy()}


async def exchange(
    channel: Channel,
    store: Store,
    peer: str,
    signals=None,
    rpc_client=None,
    control=None,
):
    # At most one unacknowledged outbound event. Incoming work never waits on its receipt.
    incoming = asyncio.create_task(channel.read())
    loop = asyncio.get_running_loop()
    pending = None
    try:
        while True:
            if rpc_client:
                try:
                    call = rpc_client.queue.get_nowait()
                except asyncio.QueueEmpty:
                    call = None
                if call is not None:
                    await channel.send(call)
            if not pending:
                pending = store.pending(peer)
                if pending:
                    seq, e = pending
                    await channel.send(request(e))
                    deadline = loop.time() + 15
            remaining = deadline - loop.time() if pending else 0.2
            if remaining <= 0:
                raise asyncio.TimeoutError()
            timeout = min(remaining, 0.2) if rpc_client else remaining
            done, _ = await asyncio.wait([incoming], timeout=timeout)
            if not done:
                continue
            if incoming in done:
                msg = incoming.result()
                if msg.get("jsonrpc") != rpc.RPC_VERSION or not isinstance(msg.get("id"), str):
                    raise ValueError("invalid RPC")
                if signals is not None and msg.get("method") == rpc.DIRECT_ALPN:
                    if not signals.full():
                        signals.put_nowait(msg)
                elif msg.get("method") == rpc.SEND_MESSAGE:
                    response = accept(store, peer, msg)
                    await channel.send(response)
                elif msg.get("method") == rpc.ATTACHMENT_READ:
                    await channel.send(accept_attachment(store, peer, msg))
                elif msg.get("method") == rpc.NODE_STATUS:
                    if control:
                        try:
                            result = await control(peer, msg["method"], msg.get("params") or {})
                            response = {
                                "jsonrpc": rpc.RPC_VERSION,
                                "id": msg["id"],
                                "result": result,
                            }
                        except (ValueError, KeyError, TypeError):
                            response = {
                                "jsonrpc": rpc.RPC_VERSION,
                                "id": msg["id"],
                                "error": rpc.INVALID_EVENT.copy(),
                            }
                    else:
                        # Let a newer caller detect an older peer without dropping
                        # the authenticated channel.
                        response = {
                            "jsonrpc": rpc.RPC_VERSION,
                            "id": msg["id"],
                            "error": rpc.METHOD_NOT_FOUND.copy(),
                        }
                    await channel.send(response)
                elif rpc_client and "method" not in msg and rpc_client.resolve(msg):
                    pass
                elif pending and msg["id"] == e.eventId and "method" not in msg:
                    if "error" in msg:
                        store.ack(seq, False)
                    else:
                        result = msg["result"]
                        receipt = (
                            result["task"]["metadata"]
                            if e.kind == "request_task"
                            else result["message"]["parts"][0]["data"]
                        )
                        if receipt != {"schema": PROFILE, "received": e.eventId, "recipient": e.to}:
                            raise ValueError("invalid receipt")
                        store.ack(seq, True)
                    pending = None
                else:
                    raise ValueError("unexpected RPC")
                incoming = asyncio.create_task(channel.read())
    finally:
        incoming.cancel()
        await asyncio.gather(incoming, return_exceptions=True)


async def authenticate(stream, home, local, peer, upgrade=None):
    channel = Channel(stream, home, local, peer, upgrade=upgrade)
    await asyncio.wait_for(channel.handshake(), 35)
    hello = {"version": rpc.HELLO_VERSION, "extension": PROFILE}
    await channel.send(hello)
    if await asyncio.wait_for(channel.read(), 5) != hello:
        raise ValueError("incompatible profile")
    return channel


async def prefer_direct(relay, store, home, peer, paths, direct, resume, rpc_client, control):
    local = store.cfg.nodeId
    signals = asyncio.Queue(maxsize=2)
    forwarding = asyncio.create_task(exchange(relay, store, peer, signals, rpc_client, control))
    upgrade = asyncio.create_task(
        direct.probe(
            relay,
            signals,
            store.cfg.routing,
            local < peer,
            peer,
            lambda pipe: authenticate(pipe, home, local, peer, resume.METHOD),
        )
    )
    try:
        done, _ = await asyncio.wait([forwarding, upgrade], return_when=asyncio.FIRST_COMPLETED)
        if upgrade not in done:
            return forwarding.result()
        pipe, channel = upgrade.result()
        # Stop the old sender before the new sender reads the persistent outbox.
        forwarding.cancel()
        await asyncio.gather(forwarding, return_exceptions=True)
        resume.remember(store, home, peer, pipe, channel)
        paths[peer] = "direct"
        log.info("peer authenticated: %s via direct", peer)
        await exchange(channel, store, peer, rpc_client=rpc_client, control=control)
    finally:
        forwarding.cancel()
        upgrade.cancel()
        _, result = await asyncio.gather(forwarding, upgrade, return_exceptions=True)
        if isinstance(result, tuple):
            pipe, _ = result
            await direct.close_pipe(pipe)


def connect_hub(cfg, route, limit=LIMIT):
    hub = cfg.hub
    tls = ssl.create_default_context(cafile=hub.ca) if hub.url.startswith("wss:") else None
    return DirectConnect(
        f"{hub.url}/{cfg.nodeId}/{route}",
        additional_headers={"Authorization": "Bearer " + hub.token},
        ssl=tls,
        happy_eyeballs_delay=0.25,
        proxy=None,
        compression=None,
        max_size=limit,
        close_timeout=2,
    )


async def link(
    store: Store,
    home: Path,
    peer: str,
    online: set[str],
    paths=None,
    calls=None,
    control=None,
):
    cfg = store.cfg
    if paths is None:
        paths = {}
    direct = None
    if peer in cfg.direct_peers:
        try:
            from . import direct, resume
        except (ImportError, AttributeError, OSError) as exc:
            direct = None
            log.warning("direct transport unavailable (%s), using relay", type(exc).__name__)
    retry = 0.5
    while True:
        rpc_client = PeerRPC()
        if calls is not None:
            calls[peer] = rpc_client
        try:
            if direct:
                cached = await resume.reconnect(
                    store,
                    home,
                    peer,
                    lambda pipe: authenticate(pipe, home, cfg.nodeId, peer, resume.METHOD),
                )
                if cached:
                    pipe, channel = cached
                    try:
                        retry = 0.5
                        online.add(peer)
                        paths[peer] = "direct"
                        log.info("peer reconnected: %s via cached direct path", peer)
                        await exchange(channel, store, peer, rpc_client=rpc_client, control=control)
                    finally:
                        await pipe.close()
                    continue
            async with connect_hub(cfg, peer) as ws:
                channel = await authenticate(
                    ws, home, cfg.nodeId, peer, direct.METHOD if direct else None
                )
                retry = 0.5
                online.add(peer)
                paths[peer] = "relay"
                log.info("peer authenticated: %s via relay", peer)
                if direct and channel.tls.selected_alpn_protocol() == direct.METHOD:
                    await prefer_direct(
                        channel, store, home, peer, paths, direct, resume, rpc_client, control
                    )
                else:
                    if direct:
                        # A verified peer has disabled direct mode or downgraded.
                        resume.forget(store, peer)
                    await exchange(channel, store, peer, rpc_client=rpc_client, control=control)
        except ConnectionClosedOK:
            log.debug("peer %s closed the connection", peer)
        except (
            OSError,
            WebSocketException,
            EOFError,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            asyncio.TimeoutError,
        ) as exc:
            log.warning("peer %s disconnected (%s)", peer, type(exc).__name__)
        finally:
            if calls is not None and calls.get(peer) is rpc_client:
                calls.pop(peer, None)
            rpc_client.fail(ConnectionError("peer channel closed"))
            online.discard(peer)
            paths.pop(peer, None)
        await asyncio.sleep(retry + random.uniform(0, 0.2))
        retry = min(15, retry * 2)
