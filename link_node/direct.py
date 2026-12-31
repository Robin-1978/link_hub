"""Negotiate an ordered WebRTC channel through the authenticated relay."""

import asyncio
import logging
import secrets

from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription

from ._protocol import DIRECT_ALPN as METHOD
from ._protocol import RPC_VERSION

log = logging.getLogger(__name__)
TIMEOUT = 18
RETRY = 30


class DataPipe:
    """Bounded binary transport for the same pinned TLS channel used on the relay."""

    def __init__(self, channel):
        self.dc = channel
        self.inbox = asyncio.Queue(maxsize=32)
        self.ready = asyncio.Event()
        self.done = False
        self.dc.on("open", self.ready.set)
        self.dc.on("close", self.end)
        self.dc.on("message", self.receive)

    def end(self):
        self.done = True
        self.ready.set()
        if not self.inbox.full():
            self.inbox.put_nowait(None)

    def receive(self, data):
        if not isinstance(data, bytes) or len(data) > 65536 or self.inbox.full():
            self.end()
        elif not self.done:
            self.inbox.put_nowait(data)

    async def recv(self):
        if self.done:
            raise EOFError()
        data = await self.inbox.get()
        if data is None:
            raise EOFError()
        return data

    async def send(self, data):
        if self.done or self.dc.readyState != "open" or self.dc.bufferedAmount > 512 * 1024:
            raise ConnectionError("direct channel unavailable")
        self.dc.send(data)

    async def wait_open(self):
        await self.ready.wait()
        if self.done:
            raise ConnectionError("direct path closed during negotiation")


def _cancel_ice_transactions(pc):
    """Cancel aioice retry handles before its UDP transport is closed.

    aiortc 1.15 can leave a STUN transaction timer behind when an ICE
    negotiation is cancelled during the answer timeout. Closing the UDP
    transport first then makes the timer call ``sendto`` on a dead socket and
    produces an avoidable asyncio error. These are private aioice fields, so
    every access is guarded and the normal close path remains the fallback.
    """
    for ice in getattr(pc, "_RTCPeerConnection__iceTransports", ()):
        connection = getattr(ice, "_connection", None)
        if connection is None:
            continue
        for pair in getattr(connection, "_check_list", ()):
            task = getattr(pair, "task", None)
            if task is not None and not task.done():
                task.cancel()
        for protocol in getattr(connection, "_protocols", ()):
            for transaction in tuple(getattr(protocol, "transactions", {}).values()):
                handle = getattr(transaction, "_Transaction__timeout_handle", None)
                if handle is not None:
                    handle.cancel()
                future = getattr(transaction, "_Transaction__future", None)
                if future is not None and not future.done():
                    future.cancel()


async def close_pipe(pipe):
    """Close a direct pipe without leaving STUN retries behind."""
    _cancel_ice_transactions(pipe.pc)
    await pipe.pc.close()


class Pipe(DataPipe):
    def __init__(self, stun):
        servers = [RTCIceServer(urls=stun)] if stun else []
        self.pc = RTCPeerConnection(RTCConfiguration(iceServers=servers))
        super().__init__(self.pc.createDataChannel("link", negotiated=True, id=0))

        @self.pc.on("connectionstatechange")
        def state_changed():
            if self.pc.connectionState in {"failed", "closed"}:
                self.end()

    def selected_pair(self):
        # aiortc 1.15 doesn't expose the nominated pair through getStats().
        # Never substitute an arbitrary address advertised by the remote SDP.
        ice = self.pc.sctp.transport.transport
        pair = ice._connection._nominated[1]
        return pair.local_addr, pair.remote_addr

    async def close(self):
        await close_pipe(self)

    async def answer(self, sdp):
        # This transport has exactly one application data channel and no media.
        media = [line for line in sdp.splitlines() if line.startswith("m=")]
        if len(media) != 1 or not media[0].startswith("m=application "):
            raise ValueError("expected a data-only offer")
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="offer"))
        await self.pc.setLocalDescription(await self.pc.createAnswer())
        return self.pc.localDescription.sdp

    async def negotiate(self, relay, signals, offer):
        async def send(ident):
            desc = self.pc.localDescription
            await relay.send(
                {
                    "jsonrpc": RPC_VERSION,
                    "method": METHOD,
                    "id": ident,
                    "params": {"type": desc.type, "sdp": desc.sdp},
                }
            )

        if offer is None:
            ident = secrets.token_hex(16)
            await self.pc.setLocalDescription(await self.pc.createOffer())
            await send(ident)
            while True:
                answer = await signals.get()
                if answer["id"] == ident:
                    break
            await self.pc.setRemoteDescription(
                RTCSessionDescription(sdp=answer["params"]["sdp"], type="answer")
            )
        else:
            await self.answer(offer["params"]["sdp"])
            await send(offer["id"])
        await self.wait_open()


async def probe(relay, signals, config, initiator, peer, authenticate):
    """Keep the relay serving while testing a replacement. No application sends here."""
    while True:
        offer = None if initiator else await signals.get()
        pipe = None
        try:
            pipe = Pipe(config.stun)

            async def establish(pipe=pipe, offer=offer):
                await pipe.negotiate(relay, signals, offer)
                return await authenticate(pipe)

            channel = await asyncio.wait_for(establish(), TIMEOUT)
            return pipe, channel
        except asyncio.CancelledError:
            if pipe:
                await pipe.close()
            raise
        except Exception as exc:  # noqa: BLE001 - An optional ICE probe cannot own the relay task.
            # Optional ICE/SDP errors must not take down a healthy authenticated relay.
            log.info("direct path to %s unavailable (%s)", peer, type(exc).__name__)
            if pipe:
                await pipe.close()
            if initiator:
                await asyncio.sleep(RETRY)
