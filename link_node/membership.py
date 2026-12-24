"""Outbound Hub control channel. Keep it independent of existing direct and relay links."""

import asyncio
import hashlib
import json
import re
import secrets

from websockets.exceptions import WebSocketException

from ._protocol import NAME
from .config import Config, Hub
from .contacts import editable
from .local import save
from .transport import connect_hub

NUMBER = r"[0-9]{4}-[0-9]{4}"


class Membership:
    def __init__(self, node):
        self.node = node
        self.online = self.sponsor = False
        self.number = None
        self.configured = asyncio.Event()
        if node.cfg.hub:
            self.configured.set()
        self.joining = asyncio.Lock()

    @property
    def state(self):
        return {"online": self.online, "number": self.number, "sponsor": self.sponsor}

    async def run(self):
        await self.configured.wait()
        delay = 1
        while True:
            try:
                async with connect_hub(self.node.cfg, "control/v1", 1024) as ws:
                    info = json.loads(await asyncio.wait_for(ws.recv(), 10))
                    if not re.fullmatch(NUMBER, info["number"]):
                        raise ValueError("invalid number")
                    self.number = info["number"]
                    self.online = True
                    self.sponsor = info.get("sponsor") is True
                    delay = 1
                    async for message in ws:
                        data = json.loads(message)
                        if (
                            re.fullmatch("[a-f0-9]{64}", data["request"])
                            and re.fullmatch(NAME, data["from"])
                            and re.fullmatch(NUMBER, data["number"])
                        ):
                            self.node.management.pairing.receive(data)
            except (
                WebSocketException,
                OSError,
                asyncio.TimeoutError,
                KeyError,
                TypeError,
                ValueError,
                RecursionError,
                AttributeError,
            ):
                pass
            finally:
                self.online = self.sponsor = False
            await asyncio.sleep(delay)
            delay = min(30, delay * 2)

    async def invite(self):
        if not self.sponsor:
            raise ValueError("当前 Hub 未授权本节点邀请新设备入网")
        async with connect_hub(self.node.cfg, "sponsor/v1", 128) as ws:
            ticket = await asyncio.wait_for(ws.recv(), 5)
            if not isinstance(ticket, str) or not re.fullmatch("[A-Za-z0-9_-]{43}", ticket):
                raise ValueError("入网凭据无效")
            return {"link": self.node.cfg.hub.url + "#join=" + ticket}

    async def join(self, link):
        url, sep, ticket = link.strip().partition("#join=")
        if not sep or not re.fullmatch("[A-Za-z0-9_-]{43}", ticket):
            raise ValueError("入网链接格式不正确")
        async with self.joining:
            if self.node.cfg.hub:
                raise ValueError("本节点已经配置 Hub")
            _, cfg = editable(self.node)
            # Save a recoverable private key before redeeming the ticket, in case the receipt
            # or disk write is interrupted. The one-time ticket is never persisted.
            pending = self.node.home / "joining.json"
            hub = Hub(url=url, token=secrets.token_urlsafe(32))
            if pending.exists():
                prior = Hub.model_validate_json(pending.read_bytes())
                if prior.url == url:
                    hub = prior
            save(pending, hub.model_dump_json().encode())
            cfg.hub = hub
            cfg = Config.model_validate(cfg.model_dump())
            enrollment = cfg.model_copy(update={"hub": hub.model_copy(update={"token": ticket})})
            try:
                async with connect_hub(enrollment, "enroll/v1", 128) as ws:
                    await ws.send(hashlib.sha256(hub.token.encode()).hexdigest())
                    if await asyncio.wait_for(ws.recv(), 5) != "enrolled":
                        raise ValueError("未能完成登记")
            except (WebSocketException, asyncio.TimeoutError, OSError):
                # A lost receipt must not orphan an already enrolled name.
                async with connect_hub(cfg, "control/v1", 1024) as ws:
                    await asyncio.wait_for(ws.recv(), 5)
            path, change = editable(self.node)
            change.hub = hub
            save(path, (change.model_dump_json(indent=2) + "\n").encode())
            self.node.cfg.hub = hub
            self.configured.set()
            pending.unlink(missing_ok=True)
            return {"ok": True}
