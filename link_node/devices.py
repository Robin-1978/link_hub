"""Local approval, pinned TLS and one independent relay route per user/device binding."""

import asyncio
import hashlib
import hmac
import json
import logging
import secrets
import sqlite3
import ssl
import time
from datetime import datetime, timezone

import qrcode
from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from websockets.exceptions import WebSocketException

from ._protocol import DEVICE_BIND, DeviceBind, Request
from ._protocol import DEVICE_PROFILE as PROFILE
from .contacts import fingerprint
from .device_api import Session, response
from .device_routes import DeviceRoutes
from .transport import TLSStream, connect_hub

log = logging.getLogger(__name__)
LIFETIME = 300


def slot(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def owner_pin(node, name):
    # Recreating a user under the same label must not revive their old bindings.
    agent = node.cfg.agents.get(name)
    if agent and agent.human:
        return hashlib.sha256(agent.token.encode()).digest()
    return None


async def handshake(ws, node, certificate=None):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.set_alpn_protocols([PROFILE])
    ctx.load_cert_chain(node.home / f"{node.cfg.nodeId}.crt", node.home / "node.key")
    if certificate:
        ctx.load_verify_locations(cadata=certificate)
        ctx.verify_mode = ssl.CERT_REQUIRED
    channel = TLSStream(ws, ctx, server=True, pin=certificate)
    await channel.handshake()
    if channel.tls.selected_alpn_protocol() != PROFILE:
        raise ValueError("wrong device protocol")
    return channel


class Devices:
    def __init__(self, node):
        self.node = node
        self.db = node.store.db
        self.revision = 0
        self.pending = {}
        self.invitation = self.decision = None
        self.listeners = {}
        self.online = set()
        self.direct = set()

    def start(self):
        for row in self.db.execute("SELECT * FROM devices").fetchall():
            if owner_pin(self.node, row["owner"]) != row["owner_pin"]:
                self.revoke(row["id"])
            elif self.node.cfg.hub:
                self.listen(row)

    def listen(self, row):
        self.listeners[row["id"]] = asyncio.create_task(self.serve(row))

    def authorized(self, row):
        return (
            self.listeners.get(row["id"]) is asyncio.current_task()
            and owner_pin(self.node, row["owner"]) == row["owner_pin"]
        )

    def state(self):
        return {
            "pending": self.pending,
            "bindings": [
                dict(row)
                | {
                    "writable": bool(row["writable"]),
                    "admin": bool(row["admin"]),
                    "online": row["id"] in self.online,
                    "path": "direct"
                    if row["id"] in self.direct
                    else "relay"
                    if row["id"] in self.online
                    else "offline",
                }
                for row in self.db.execute(
                    "SELECT id, owner, writable, admin, created FROM devices"
                )
            ],
        }

    def invite(self, name, writable, *, admin=False):
        cfg = self.node.cfg
        if not cfg.hub or not owner_pin(self.node, name):
            raise ValueError("请选择本机个人身份并配置 Hub")
        if self.invitation and not self.invitation.done():
            raise ValueError("已有设备正在绑定")
        token = secrets.token_urlsafe(32)
        code = secrets.token_urlsafe(32)
        self.pending = {
            "id": secrets.token_hex(16),
            "owner": name,
            "writable": writable,
            "admin": admin,
            "expires": int(time.time()) + LIFETIME,
            "status": "waiting",
        }
        data = {
            "protocol": PROFILE,
            "hub": cfg.hub.url,
            "node": cfg.nodeId,
            "fingerprint": self.node.management.fingerprint,
            "ticket": token,
            "code": code,
            "owner": name,
            "writable": writable,
            "expires": self.pending["expires"],
        }
        if admin:
            data["admin"] = True
        # Only the one-time owner response contains these secrets.
        text = json.dumps(data, separators=(",", ":"))
        qr = qrcode.QRCode(border=4)
        qr.add_data(text)
        matrix = qr.get_matrix()
        self.decision = asyncio.get_running_loop().create_future()
        self.invitation = asyncio.create_task(self.enroll(slot(token), code))
        self.revision += 1
        return {"id": self.pending["id"], "invitation": text, "qr": matrix}

    def decide(self, ident, action):
        if (
            ident != self.pending.get("id")
            or self.decision.done()
            or time.time() >= self.pending["expires"]
        ):
            raise ValueError("绑定请求已失效")
        if action == "cancel":
            self.invitation.cancel()
            self.pending = {}
            self.revision += 1
        elif self.pending["status"] == "confirm":
            self.decision.set_result(action == "approve")
        else:
            raise ValueError("请等待设备提交证书")

    def revoke(self, ident):
        with self.db:
            if not self.db.execute("DELETE FROM devices WHERE id=?", (ident,)).rowcount:
                raise ValueError("未知设备")
        task = self.listeners.pop(ident, None)
        if task:
            task.cancel()
        self.revision += 1

    async def enroll(self, route, code):
        status = "failed"
        try:
            await asyncio.wait_for(self.exchange(route, code), LIFETIME)
            status = "bound" if self.decision.result() else "rejected"
        except asyncio.TimeoutError:
            status = "expired"
        except (
            ValueError,
            TypeError,
            RecursionError,
            InvalidSignature,
            UnsupportedAlgorithm,
            OSError,
            EOFError,
            WebSocketException,
            sqlite3.Error,
        ) as exc:
            log.info("device enrollment failed (%s)", type(exc).__name__)
        finally:
            if self.pending:
                self.pending["status"] = status
            self.revision += 1

    async def exchange(self, route, code):
        async with connect_hub(self.node.cfg, "listen/" + route) as ws:
            if await ws.recv() != b"connected":
                raise ValueError("invalid relay")
            channel = await asyncio.wait_for(handshake(ws, self.node), 10)
            req = Request.model_validate(await asyncio.wait_for(channel.read(), 10))
            params = DeviceBind.model_validate(req.params)
            if req.method != DEVICE_BIND or not hmac.compare_digest(code, params.code):
                raise ValueError("invalid binding")
            cert = x509.load_pem_x509_certificate(params.certificate.encode("ascii"))
            cert.verify_directly_issued_by(cert)
            if (
                not cert.not_valid_before_utc
                <= datetime.now(timezone.utc)
                < cert.not_valid_after_utc
            ):
                raise ValueError("invalid device certificate")
            pin = fingerprint(cert)
            ident = pin.replace(":", "")
            owner = self.pending["owner"]
            user_pin = owner_pin(self.node, owner)
            if (
                not user_pin
                or pin == self.node.management.fingerprint
                or slot(params.routeToken) == route
            ):
                raise ValueError("invalid device")
            self.pending.update(status="confirm", fingerprint=pin)
            self.revision += 1
            closed = asyncio.create_task(ws.wait_closed())
            try:
                await asyncio.wait([closed, self.decision], return_when=asyncio.FIRST_COMPLETED)
                if closed.done():
                    raise ConnectionError("binding disconnected")
                approved = self.decision.result()
            finally:
                closed.cancel()
            if approved:
                with self.db:
                    self.db.execute(
                        """INSERT INTO devices(id, owner, owner_pin, certificate, slot, writable, created, admin)
                        VALUES(?,?,?,?,?,?,?,?)""",
                        (
                            ident,
                            owner,
                            user_pin,
                            cert.public_bytes(serialization.Encoding.DER),
                            slot(params.routeToken),
                            self.pending["writable"],
                            int(time.time()),
                            self.pending["admin"],
                        ),
                    )
                self.listen(
                    self.db.execute("SELECT * FROM devices WHERE id=?", (ident,)).fetchone()
                )
            await channel.send(response(req.id, {"approved": approved, "id": ident}))

    async def serve(self, row):
        ident = row["id"]
        delay = 0.25
        while self.authorized(row):
            try:
                async with connect_hub(self.node.cfg, "listen/" + row["slot"]) as ws:
                    if await ws.recv() != b"connected":
                        raise ValueError("invalid relay")
                    channel = await asyncio.wait_for(
                        handshake(ws, self.node, row["certificate"]), 10
                    )
                    if not self.authorized(row):
                        return
                    self.online.add(ident)
                    self.revision += 1
                    delay = 0.25
                    try:
                        routes = DeviceRoutes(
                            self.node,
                            ident,
                            channel,
                            lambda pipe: handshake(pipe, self.node, row["certificate"]),
                        )
                        try:
                            await Session(self.node, row).run(routes)
                        finally:
                            await routes.close()
                    finally:
                        self.online.discard(ident)
                        self.revision += 1
            except (
                OSError,
                WebSocketException,
                EOFError,
                ValueError,
                TypeError,
                RecursionError,
                asyncio.TimeoutError,
            ) as exc:
                log.debug("device disconnected (%s)", type(exc).__name__)
            await asyncio.sleep(delay)
            delay = min(15, 2 * delay)

    async def close(self):
        tasks = list(self.listeners.values())
        if self.invitation:
            tasks.append(self.invitation)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
