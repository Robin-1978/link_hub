"""Short-lived encrypted invitations and owner-approved online contact requests."""

import asyncio
import hashlib
import logging
import re
import secrets
import time

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.fernet import Fernet, InvalidToken
from cryptography.x509 import ExtensionNotFound
from pydantic import Field
from websockets.exceptions import WebSocketException

from ._protocol import NAME, Address, Name, PairingProof
from .contacts import checked_pin, fingerprint, update
from .membership import NUMBER
from .model import Model
from .transport import connect_hub

LIFETIME = 300
CODE = re.compile(rf"lh1\.({NAME})\.({NAME})\.([A-Za-z0-9_-]{{43}})")


class Introduction(Model):
    address: Address
    node: Name
    target: Name | None
    certificate: str = Field(max_length=6144)
    nonce: str = Field(pattern="^[a-f0-9]{64}$")
    note: str = Field(default="", max_length=100, pattern=r"^[^\p{C}]*$")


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
        self.task = asyncio.create_task(self.run(self.exchange, name, target, code, match[3], host))

    def request(self, name, target, note):
        if not self.node.membership.online:
            raise ValueError("识别号服务未连接，请检查 Hub 和 pairingDb")
        if self.task and not self.task.done():
            raise ValueError("本机已有配对进行中")
        dest, slash, agent = target.partition("/")
        if re.fullmatch("[0-9]{8}", dest):
            dest = dest[:4] + "-" + dest[4:]
        if not re.fullmatch(rf"{NAME}|{NUMBER}", dest) or (slash and not re.fullmatch(NAME, agent)):
            raise ValueError("请填写识别号、节点名或节点/身份")
        if dest in {self.node.cfg.nodeId, self.node.membership.number}:
            raise ValueError("请使用本机会话")
        self.begin("request", name, secrets.token_hex(32), dest, agent or None, note)
        self.state["peer"] = target

    def receive(self, data):
        if self.task and not self.task.done():
            return
        self.begin("answer", None, data["request"], data["from"], None, "")
        self.state["number"] = data["number"]

    def begin(self, role, name, key, dest, agent, note):
        self.state = {
            "id": secrets.token_hex(12),
            "role": role,
            "status": "connecting",
            "expires": int(time.time()) + LIFETIME,
        }
        if name:
            self.state["owner"] = f"{self.node.cfg.nodeId}/{name}"
        self.task = asyncio.create_task(self.run(self.introduce, name, key, dest, agent, note))

    def end(self, status):
        self.state.pop("code", None)
        self.state["status"] = status

    def decide(self, ident, action, name=None):
        if self.state.get("id") != ident or not self.task or self.task.done():
            raise ValueError("邀请已失效")
        status = self.state["status"]
        if status == "confirm" and action in {"approve", "reject"}:
            if action == "approve" and self.state.get("selectable"):
                if name not in self.node.cfg.agents:
                    raise ValueError("请选择接收申请的本机身份")
                self.state["owner"] = f"{self.node.cfg.nodeId}/{name}"
            elif name is not None:
                raise ValueError("本次申请已指定接收身份")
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

    async def run(self, exchange, *args):
        try:
            # Publish the final status only after the transport's __aexit__.
            # A client observing it can then immediately open the next request.
            outcome = await asyncio.wait_for(exchange(*args), LIFETIME)
            self.end(outcome)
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
        except Exception as exc:  # noqa: BLE001 - Redact vendor exceptions at the pairing task boundary.
            # A transport or certificate failure must not leak keys, frames or tokens to logs.
            logging.getLogger(__name__).warning("Unexpected pairing failure (%s)", type(exc).__name__)
            self.end("failed")

    async def approval_failure(self, ws):
        self.end("confirm")
        self.decision = asyncio.get_running_loop().create_future()
        closed = asyncio.create_task(ws.wait_closed())
        try:
            await asyncio.wait([self.decision, closed], return_when=asyncio.FIRST_COMPLETED)
            if closed.done():
                return "failed"
        finally:
            closed.cancel()
            await asyncio.gather(closed, return_exceptions=True)
        if not self.decision.result():
            await ws.send("reject")
            return "rejected"
        return None

    async def introduce(self, name, key, dest, agent, note):
        """Public introduction metadata uses the authenticated Hub. Messages use pinned mTLS."""
        cfg = self.node.cfg
        role = self.state["role"]
        pem = (self.node.home / f"{cfg.nodeId}.crt").read_text()
        async with connect_hub(cfg, f"{role}/{key}", 9000) as ws:
            if role == "request":
                await ws.send(dest)
                remote = await ws.recv()
                if (
                    not isinstance(remote, str)
                    or not re.fullmatch(NAME, remote)
                    or (dest != remote and not re.fullmatch(NUMBER, dest))
                ):
                    raise ValueError("wrong destination")
                await ws.send(
                    Introduction(
                        address=self.state["owner"],
                        node=remote,
                        target=agent,
                        note=note,
                        certificate=pem,
                        nonce=key,
                    )
                    .model_dump_json()
                    .encode()
                )
                self.end("applying")
            else:
                remote = dest
                if await ws.recv() != "ready":
                    raise ValueError("invalid introduction")
            frame = await ws.recv()
            if frame == "rejected":
                return "rejected"
            if not isinstance(frame, bytes) or not frame:
                raise ValueError("missing introduction")
            sender, payload = frame.split(b" ", 1)
            other = Introduction.model_validate_json(payload)
            peer, actor = other.address.split("/")
            if (
                peer != remote
                or sender != peer.encode()
                or peer == cfg.nodeId
                or other.node != cfg.nodeId
                or other.nonce != key
            ):
                raise ValueError("identity mismatch")
            _, cert = checked_pin(self.node, peer, other.certificate)
            self.state.update(peer=other.address, fingerprint=fingerprint(cert))
            if role == "answer":
                if other.target and other.target not in cfg.agents:
                    await ws.send("reject")
                    return "rejected"
                self.state.update(note=other.note, selectable=not other.target)
                if other.target:
                    self.state["owner"] = f"{cfg.nodeId}/{other.target}"
                if failure := await self.approval_failure(ws):
                    return failure
                name = self.state["owner"].split("/")[1]
                await ws.send(
                    Introduction(
                        address=self.state["owner"],
                        node=peer,
                        target=actor,
                        certificate=pem,
                        nonce=key,
                    )
                    .model_dump_json()
                    .encode()
                )
            else:
                if other.target != name or (agent and agent != actor):
                    raise ValueError("approval mismatch")
                self.end("saving")
                await ws.send("accept")
            if await ws.recv() != "paired":
                raise ValueError("missing receipt")
            update(self.node, name, other.address, [], certificate=other.certificate)
            return "paired"

    async def exchange(self, name, target, code, secret, host):
        key = (secret + "=").encode()
        cipher = Fernet(key)
        slot = hashlib.sha256(key).hexdigest()
        local = self.node.cfg.nodeId
        owner = self.state["owner"]
        pem = (self.node.home / f"{local}.crt").read_text()

        def seal(to, nonce):
            me = PairingProof(address=owner, to=to, certificate=pem, nonce=nonce, response=host)
            return cipher.encrypt(me.model_dump_json().encode())

        def verify(frame):
            if not isinstance(frame, bytes) or not frame:
                raise ValueError("missing proof")
            sender, proof = frame.split(b" ", 1)
            other = PairingProof.model_validate_json(cipher.decrypt(proof, ttl=LIFETIME))
            peer = other.address.split("/")[0]
            if (
                other.to != owner
                or other.response == host
                or peer == local
                or peer.encode() != sender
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
                if failure := await self.approval_failure(ws):
                    return failure
                await ws.send(seal(other.address, other.nonce))
            else:
                nonce = secrets.token_hex(16)
                await ws.send(seal(target, nonce))
                self.end("applying")
                message = await ws.recv()
                if message == "rejected":
                    return "rejected"
                other = verify(message)
                if other.nonce != nonce or other.address != target:
                    raise ValueError("approval mismatch")
                self.end("saving")
                await ws.send("accept")
            if await ws.recv() != "paired":
                raise ValueError("missing pairing receipt")
            update(self.node, name, other.address, [], certificate=other.certificate)
            return "paired"
