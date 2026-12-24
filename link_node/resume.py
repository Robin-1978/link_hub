"""Reconnect over the last authenticated WebRTC UDP pair without Hub signaling."""

import asyncio
import hashlib
import ipaddress
import logging
import os
import socket
import sqlite3
import time

from aiortc import (
    RTCCertificate,
    RTCDataChannel,
    RTCDataChannelParameters,
    RTCDtlsFingerprint,
    RTCDtlsParameters,
    RTCDtlsTransport,
    RTCSctpTransport,
)
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

from ._protocol import RESUME_ALPN as METHOD
from .direct import DataPipe

log = logging.getLogger(__name__)
MAX_AGE = 24 * 3600
TIMEOUT = 2.5
HEARTBEAT = 5


def endpoint(address):
    host, port = address
    ip = ipaddress.ip_address(host)
    if ip.is_multicast or ip.is_unspecified or "%" in host or not 1 <= port <= 65535:
        raise ValueError("invalid direct endpoint")
    return str(ip), port


def forget(store, peer):
    with store.db:
        store.db.execute("DELETE FROM direct_paths WHERE peer=?", (peer,))


def remember(store, home, peer, pipe, channel):
    try:
        if channel.tls.selected_alpn_protocol() != METHOD:
            forget(store, peer)
            return
        src, dst = pipe.selected_pair()
        cert = x509.load_pem_x509_certificate((home / f"{store.cfg.nodeId}.crt").read_bytes())
        remote_pin = hashlib.sha256(channel.tls.getpeercert(binary_form=True)).digest()
        save_pair(store, peer, cert.fingerprint(hashes.SHA256()), remote_pin, src, dst)
    except (AttributeError, KeyError, TypeError, ValueError, OSError, sqlite3.Error) as exc:
        # Optional cache: keep a working direct channel on incompatible ICE versions.
        log.info("no reusable path for %s (%s)", peer, type(exc).__name__)


def save_pair(store, peer, local_pin, remote_pin, src, dst):
    if not store.cfg.direct or peer not in store.cfg.direct.peers:
        return
    with store.db:
        store.db.execute(
            """INSERT OR REPLACE INTO direct_paths
               (peer,verified,local_pin,remote_pin,local_ip,local_port,remote_ip,remote_port)
               VALUES (?,?,?,?,?,?,?,?)""",
            (peer, int(time.time()), local_pin, remote_pin, *endpoint(src), *endpoint(dst)),
        )


class FixedUDP(asyncio.DatagramProtocol):
    """The narrow datagram interface used by aiortc's DTLS transport."""

    def __init__(self, controlling):
        self.role = "controlling" if controlling else "controlled"
        self.packets = asyncio.Queue(maxsize=128)
        self.transport = None

    def datagram_received(self, data, addr):
        # A connected socket accepts only this peer. Ignore NAT probes and non-DTLS traffic.
        if data and 20 <= data[0] < 64 and not self.packets.full():
            self.packets.put_nowait(data)

    async def _recv(self):
        return await self.packets.get()

    async def _send(self, data):
        self.transport.sendto(data)

    async def open(self, src, dst):
        self.transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: self, local_addr=src, remote_addr=dst, flags=socket.AI_NUMERICHOST
        )
        if os.name == "nt":
            from .windows import allow_late_udp_peer

            allow_late_udp_peer(self.transport.get_extra_info("socket"))
        # Both sides must send from the original port, including the DTLS server.
        self.transport.sendto(b"\x00")


class ReconnectedPipe(DataPipe):
    """Fresh DTLS and SCTP over a known path. No SDP, ICE passwords or session keys on disk."""

    def __init__(self, controlling, certificate):
        self.udp = FixedUDP(controlling)
        self.dtls = RTCDtlsTransport(self.udp, [certificate])
        self.sctp = RTCSctpTransport(self.dtls)
        params = RTCDataChannelParameters(label="link", negotiated=True, id=0)
        super().__init__(RTCDataChannel(self.sctp, params))
        self.heartbeat = None
        self.last_seen = time.monotonic()

        @self.dtls.on("statechange")
        def changed():
            if self.dtls.state in {"failed", "closed"}:
                self.end()

    def receive(self, data):
        self.last_seen = time.monotonic()
        if data != "alive":
            super().receive(data)

    async def watch(self):
        # The fixed path no longer has an ICE consent timer. Bound idle failures as well.
        try:
            while not self.done:
                await asyncio.sleep(HEARTBEAT)
                if (
                    time.monotonic() - self.last_seen > 3 * HEARTBEAT
                    or self.dc.readyState != "open"
                ):
                    return
                self.dc.send("alive")
        finally:
            self.end()

    async def open(self, src, dst, remote_pin):
        await self.udp.open(src, dst)
        pin = RTCDtlsFingerprint(algorithm="sha-256", value=remote_pin.hex(":"))
        await self.dtls.start(RTCDtlsParameters(fingerprints=[pin]))
        if self.dtls.state != "connected":
            raise ConnectionError("direct DTLS handshake failed")
        await self.sctp.start(self.sctp.getCapabilities(), self.sctp.port)
        await self.wait_open()

    async def close(self):
        self.end()
        try:
            if self.heartbeat:
                self.heartbeat.cancel()
                await asyncio.gather(self.heartbeat, return_exceptions=True)
            await self.sctp.stop()
        finally:
            try:
                await self.dtls.stop()
            finally:
                if self.udp.transport:
                    # On Windows a pending overlapped send can keep the UDP
                    # port bound after close(). Reconnect needs that exact port.
                    if os.name == "nt":
                        self.udp.transport.abort()
                    else:
                        self.udp.transport.close()


async def reconnect(store, home, peer, authenticate):
    """Return an authenticated pipe or let the caller fall back to the relay."""
    cfg = store.cfg
    if not cfg.direct or peer not in cfg.direct.peers or peer not in cfg.peers:
        return None
    pipe = None
    try:
        row = store.db.execute("SELECT * FROM direct_paths WHERE peer=?", (peer,)).fetchone()
        if not row:
            return None
        cert = x509.load_pem_x509_certificate((home / f"{cfg.nodeId}.crt").read_bytes())
        remote = x509.load_pem_x509_certificate((home / "peers" / f"{peer}.crt").read_bytes())
        local_pin = cert.fingerprint(hashes.SHA256())
        remote_pin = remote.fingerprint(hashes.SHA256())
        if not (
            0 <= time.time() - row["verified"] < MAX_AGE
            and row["local_pin"] == local_pin
            and row["remote_pin"] == remote_pin
        ):
            forget(store, peer)
            return None
        src = endpoint((row["local_ip"], row["local_port"]))
        dst = endpoint((row["remote_ip"], row["remote_port"]))
        key = serialization.load_pem_private_key((home / "node.key").read_bytes(), password=None)
        pipe = ReconnectedPipe(cfg.nodeId < peer, RTCCertificate(key=key, cert=cert))

        async def establish():
            await pipe.open(src, dst, remote_pin)
            channel = await authenticate(pipe)
            if channel.tls.selected_alpn_protocol() != METHOD:
                forget(store, peer)
                raise ConnectionError("peer does not support direct reconnect")
            return channel

        channel = await asyncio.wait_for(establish(), TIMEOUT)
        save_pair(store, peer, local_pin, remote_pin, src, dst)
        pipe.heartbeat = asyncio.create_task(pipe.watch())
        result = pipe, channel
        pipe = None  # Ownership passes to the active exchange.
        return result
    except Exception as exc:
        log.info("cached path to %s unavailable (%s)", peer, type(exc).__name__)
        return None
    finally:
        if pipe:
            await pipe.close()
