"""Optional loopback UI. Admin authority stays separate from all agent credentials."""

import asyncio
import hmac
import logging
import secrets
from pathlib import Path
from typing import Literal

from aiohttp import web
from cryptography import x509
from pydantic import Field, ValidationError

from .config import Address, Model, Name, Skill
from .contacts import add_identity, connect_local, fingerprint, save, update
from .events import ID, Text
from .pairing import Pairing

ROOT = Path(__file__).with_name("web")
HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; object-src 'none'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'none'; img-src 'self' data:"
    ),
}


class Actor(Model):
    name: Name


class NewIdentity(Model):
    name: Name
    human: bool


class Local(Actor):
    other: Name


class Join(Actor):
    code: str = Field(min_length=1, max_length=200)


class Decision(Model):
    id: str
    action: Literal["approve", "reject", "cancel"]


class Contact(Actor):
    address: Address
    allowed: list[Skill] | None


class Message(Actor):
    to: str
    text: Text
    capability: Skill | None = None
    threadId: ID | None = None
    caseId: ID | None = None
    replyTo: ID | None = None


class Task(Actor):
    taskId: ID
    version: int
    action: Literal["complete", "cancel"]
    text: Text | None = None


class Console:
    def __init__(self, node):
        self.node = node
        self.key = secrets.token_urlsafe(32)
        self.pairing = Pairing(node)
        self.revision = 0
        self.host = None
        self.url_file = node.home / "console.url"
        self.fingerprint = fingerprint(
            x509.load_pem_x509_certificate((node.home / f"{node.cfg.nodeId}.crt").read_bytes())
        )

    @web.middleware
    async def guard(self, request, handler):
        if (
            request.headers.getall("Host", []) != [self.host]
            or request.headers.getall("Origin", []) not in ([], ["http://" + self.host])
            or request.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none")
        ):
            raise web.HTTPForbidden()
        if request.path.startswith("/api/"):
            auth = request.headers.get("Authorization", "")
            if not auth.isascii() or not hmac.compare_digest(auth, "Bearer " + self.key):
                raise web.HTTPUnauthorized()
        try:
            response = await handler(request)
        except (ValidationError, KeyError, TypeError, UnicodeError):
            response = web.json_response({"error": "参数无效或与现有授权冲突"}, status=400)
        except ValueError as exc:
            response = web.json_response({"error": str(exc)}, status=400)
        if not response.prepared:
            response.headers.update(HEADERS)
        return response

    async def asset(self, request):
        return web.FileResponse(ROOT / (request.path[1:] or "index.html"))

    async def state(self, request):
        node = self.node
        cfg = node.cfg
        identities = []
        for name, agent in cfg.agents.items():
            info = node.operate(name, "list_peers", {})
            info.update(
                name=name,
                human=agent.human,
                runner=agent.runner.kind if agent.runner else None,
                automatic=bool(agent.runner and agent.runner.onRequest),
            )
            identities.append(info)
        response = {
            "nodeId": cfg.nodeId,
            "fingerprint": self.fingerprint,
            "hub": cfg.hub.url if cfg.hub else None,
            "stun": cfg.direct.stun if cfg.direct else None,
            "identities": identities,
            "pairing": self.pairing.state,
        }
        name = request.query.get("name")
        peer = request.query.get("peer")
        if name and peer:
            identity = cfg.agents[name]
            owner = f"{cfg.nodeId}/{name}"
            if peer in identity.contacts or (
                peer.startswith("#") and owner in cfg.rooms.get(peer[1:], [])
            ):
                response["messages"] = node.store.recent(owner, peer)
        return web.json_response(response)

    async def changes(self, request):
        # Notify only on changes. A new stream always refreshes the snapshot.
        stream = web.StreamResponse(headers={**HEADERS, "Content-Type": "text/event-stream"})
        await stream.prepare(request)
        previous = None
        quiet = 0
        try:
            while request.transport and not request.transport.is_closing():
                version = (
                    self.node.store.db.total_changes,
                    dict(self.node.paths),
                    dict(self.pairing.state),
                    self.revision,
                )
                if previous != version:
                    await stream.write(b"data: refresh\n\n")
                    previous, quiet = version, 0
                elif quiet >= 30:
                    await stream.write(b": keepalive\n\n")
                    quiet = 0
                quiet += 1
                await asyncio.sleep(0.5)
        except ConnectionError:
            pass
        return stream

    async def action(self, request):
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        payload = await request.read()
        operation = request.match_info["operation"]
        model = {
            "identity": NewIdentity,
            "local": Local,
            "invite": Actor,
            "join": Join,
            "decision": Decision,
            "contact": Contact,
            "send": Message,
            "task": Task,
        }.get(operation)
        if model is None:
            raise web.HTTPNotFound()
        data = model.model_validate_json(payload)
        node = self.node
        if isinstance(data, Actor) and data.name not in node.cfg.agents:
            raise ValueError("未知本机身份")
        if operation == "identity":
            add_identity(node, data.name, data.human)
            self.revision += 1
        elif operation == "local":
            connect_local(node, data.name, data.other)
            self.revision += 1
        elif operation == "invite":
            self.pairing.start(data.name)
        elif operation == "join":
            self.pairing.start(data.name, data.code.strip())
        elif operation == "decision":
            self.pairing.decide(data.id, data.action)
        elif operation == "contact":
            update(node, data.name, data.address, data.allowed)
            self.revision += 1
        elif operation == "send":
            result = node.operate(
                data.name,
                "request_task" if data.capability else "send_message",
                data.model_dump(exclude={"name"}, exclude_none=True),
            )
            return web.json_response(result)
        elif operation == "task":
            params = {"taskId": data.taskId, "expectedVersion": data.version}
            if data.action == "cancel":
                node.operate(data.name, "cancel_task", params)
            else:
                if not data.text or not data.text.strip():
                    raise ValueError("请填写任务结果")
                claimed = node.operate(data.name, "claim_task", params)
                node.operate(
                    data.name,
                    "submit_result",
                    {
                        "taskId": data.taskId,
                        "claim": claimed["claim"],
                        "text": data.text,
                    },
                )
        return web.json_response({"ok": True})

    async def run(self, port):
        app = web.Application(middlewares=[self.guard], client_max_size=64 * 1024)
        for path in ["/", "/app.js", "/app.css"]:
            app.router.add_get(path, self.asset)
        app.router.add_get("/api/state", self.state)
        app.router.add_get("/api/events", self.changes, allow_head=False)
        app.router.add_post("/api/{operation}", self.action)
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=1, handler_cancellation=True)
        await runner.setup()
        try:
            site = web.TCPSite(runner, "127.0.0.1", port)
            await site.start()
            self.host = f"127.0.0.1:{runner.addresses[0][1]}"
            save(self.url_file, f"http://{self.host}/#{self.key}\n".encode())
            logging.info("Local owner console ready. Open the private URL in %s", self.url_file)
            await asyncio.Future()
        finally:
            self.url_file.unlink(missing_ok=True)
            await runner.cleanup()
            await self.pairing.close()
