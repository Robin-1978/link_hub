"""Short-lived encrypted invitations. Only a local console can authorize a new pin."""

import asyncio
import hashlib
import logging
import re
import secrets
import time

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.fernet import Fernet, InvalidToken
from cryptography.x509 import ExtensionNotFound
from websockets.exceptions import WebSocketException

from .config import NAME, Address, Model
from .contacts import checked_pin, fingerprint, update
from .transport import connect_hub

LIFETIME = 300
CODE = re.compile(rf"lh1\.({NAME})\.({NAME})\.([A-Za-z0-9_-]{{43}})")


class Identity(Model):
    address: Address
    to: Address
    certificate: str
    nonce: str
    response: bool


class Pairing:
    def __init__(self, node):
        self.node = node
        self.state = {}
        self.task = None
        self.decision = None

    def start(self, name, code=None):
        cfg = self.node.cfg
        if not cfg.hub:
            raise ValueError("请先配置共同的 Hub")
        if self.task and not self.task.done():
            raise ValueError("本机已有配对进行中")
        owner = f"{cfg.nodeId}/{name}"
        host = code is None
        if host:
            code = f"lh1.{cfg.nodeId}.{name}." + Fernet.generate_key().decode().rstrip("=")
        match = CODE.fullmatch(code)
        if not match:
            raise ValueError("邀请码格式不正确")
        target = f"{match[1]}/{match[2]}"
        if match[1] == cfg.nodeId and not host:
            raise ValueError("不能与本节点配对")
        self.state = {
            "id": secrets.token_hex(12),
            "owner": owner,
            "status": "connecting",
            "expires": int(time.time()) + LIFETIME,
            "role": "invite" if host else "join",
        }
        if not host:
            self.state["peer"] = target
        self.task = asyncio.create_task(self.run(name, target, code, match[3], host))

    def end(self, status):
        self.state.pop("code", None)
        self.state["status"] = status

    def decide(self, ident, action):
        if self.state.get("id") != ident or not self.task or self.task.done():
            raise ValueError("邀请已失效")
        status = self.state["status"]
        if status == "confirm" and action in {"approve", "reject"}:
            self.end("saving" if action == "approve" else "rejecting")
            self.decision.set_result(action == "approve")
        elif action == "cancel" and status in {"connecting", "waiting", "applying"}:
            self.end("canceled")
            self.task.cancel()
        else:
            raise ValueError("配对状态已变化")

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def run(self, name, target, code, secret, host):
        try:
            await asyncio.wait_for(self.exchange(name, target, code, secret, host), LIFETIME)
        except asyncio.TimeoutError:
            self.end("expired")
        except asyncio.CancelledError:
            raise
        except (
            InvalidToken,
            InvalidSignature,
            UnsupportedAlgorithm,
            ExtensionNotFound,
            ValueError,
        ):
            self.end("invalid")
        except (OSError, WebSocketException):
            self.end("failed")
        except Exception as exc:
            # A transport or certificate failure must not leak keys, frames or tokens to logs.
            logging.warning("Unexpected pairing failure (%s)", type(exc).__name__)
            self.end("failed")

    async def exchange(self, name, target, code, secret, host):
        key = (secret + "=").encode()
        cipher = Fernet(key)
        slot = hashlib.sha256(key).hexdigest()
        local = self.node.cfg.nodeId
        owner = self.state["owner"]
        pem = (self.node.home / f"{local}.crt").read_text()

        def seal(to, nonce):
            me = Identity(address=owner, to=to, certificate=pem, nonce=nonce, response=host)
            return cipher.encrypt(me.model_dump_json().encode())

        def verify(frame):
            if not isinstance(frame, bytes):
                raise ValueError("missing proof")
            sender, proof = frame.split(b" ", 1)
            other = Identity.model_validate_json(cipher.decrypt(proof, ttl=LIFETIME))
            peer = other.address.split("/")[0]
            if (
                other.to != owner
                or other.response == host
                or peer == local
                or peer.encode() != sender
                or not re.fullmatch("[a-f0-9]{32}", other.nonce)
            ):
                raise ValueError("identity mismatch")
            _, cert = checked_pin(self.node, peer, other.certificate)
            self.state.update(peer=other.address, fingerprint=fingerprint(cert))
            return other

        async with connect_hub(self.node.cfg, f"{self.state['role']}/{slot}", 9000) as ws:
            if host:
                if await ws.recv() != "ready":
                    raise ValueError("hub unavailable")
                self.state.update(status="waiting", code=code)
                other = verify(await ws.recv())
                self.end("confirm")
                self.decision = asyncio.get_running_loop().create_future()
                closed = asyncio.create_task(ws.wait_closed())
                try:
                    await asyncio.wait([self.decision, closed], return_when=asyncio.FIRST_COMPLETED)
                    if closed.done():
                        return self.end("failed")
                finally:
                    closed.cancel()
                    await asyncio.gather(closed, return_exceptions=True)
                if not self.decision.result():
                    await ws.send("reject")
                    return self.end("rejected")
                await ws.send(seal(other.address, other.nonce))
            else:
                nonce = secrets.token_hex(16)
                await ws.send(seal(target, nonce))
                self.end("applying")
                message = await ws.recv()
                if message == "rejected":
                    return self.end("rejected")
                other = verify(message)
                if other.nonce != nonce or other.address != target:
                    raise ValueError("approval mismatch")
                self.end("saving")
                await ws.send("accept")
            if await ws.recv() != "paired":
                raise ValueError("missing pairing receipt")
            update(self.node, name, other.address, [], certificate=other.certificate)
            self.end("paired")
