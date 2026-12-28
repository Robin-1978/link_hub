"""Authenticated, loopback-first A2A Gateway for a Link Node.

The Gateway is intentionally a thin boundary.  It authenticates the local
operator, maps A2A context and task identifiers to the Node store, and returns
standard A2A objects.  Native execution still happens through the configured
ACP, Codex, OpenCode, or other adapter workers.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
from pydantic import ValidationError

from .a2a import (
    A2AMessage,
    AgentCard,
    event_artifact,
    event_to_message,
    link_id,
    message_text,
    status_event,
    task_from_store,
)
from .adapters import adapter_descriptor
from .events import Event
from .local import save

log = logging.getLogger(__name__)

RPC_VERSION = "2.0"
ERROR_INVALID_REQUEST = {"code": -32600, "message": "Invalid Request"}
ERROR_METHOD = {"code": -32601, "message": "Method not found"}
ERROR_PARAMS = {"code": -32602, "message": "Invalid params"}
ERROR_UNAUTHORIZED = {"code": -32001, "message": "Unauthorized"}
ERROR_NOT_FOUND = {"code": -32004, "message": "Task or artifact not found"}
ERROR_UNAVAILABLE = {"code": -32005, "message": "Agent unavailable"}

HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def _error(ident, detail):
    return {"jsonrpc": RPC_VERSION, "id": ident, "error": detail.copy()}


def _success(ident, value):
    return {"jsonrpc": RPC_VERSION, "id": ident, "result": value}


class A2AGateway:
    """A local A2A server representing the coding Agents on one Node."""

    def __init__(self, node):
        self.node = node
        self.token = node.owner_key
        self.host = None
        self.url_file = node.home / "a2a.url"
        self._runner = None

    def _agent(self, request):
        name = request.match_info.get("agent")
        agent = self.node.cfg.agents.get(name)
        if not name or not agent or agent.human:
            raise web.HTTPNotFound()
        return name, agent

    def _owner(self, metadata):
        owners = [name for name, agent in self.node.cfg.agents.items() if agent.human]
        if not owners:
            raise ValueError("A2A Gateway requires a local human owner")
        requested = None
        if isinstance(metadata, dict):
            link = metadata.get("link")
            if isinstance(link, dict):
                requested = link.get("sender")
            requested = requested or metadata.get("link.sender")
        if requested:
            if not isinstance(requested, str) or "/" not in requested:
                raise ValueError("invalid link.sender")
            node, name = requested.split("/", 1)
            if node != self.node.cfg.nodeId or name not in owners:
                raise ValueError("link.sender must be a local human identity")
            return name
        return owners[0]

    def _target_owner(self, agent):
        return f"{self.node.cfg.nodeId}/{agent}"

    def _event(self, owner, ident):
        row = self.node.store.db.execute(
            "SELECT body,state FROM events WHERE owner=? AND id=? ORDER BY seq DESC LIMIT 1",
            (owner, ident),
        ).fetchone()
        if not row:
            raise ValueError("unknown Link event")
        return Event.model_validate_json(row["body"]), row["state"]

    def _messages(self, owner, event):
        rows = self.node.store.db.execute(
            """SELECT body FROM events WHERE owner=? AND peer=? AND thread=?
               ORDER BY seq LIMIT 50""",
            (owner, event.sender, event.threadId),
        ).fetchall()
        result = []
        for row in rows:
            try:
                current = Event.model_validate_json(row["body"])
            except ValueError:
                continue
            result.append(event_to_message(current, role="agent" if current.sender == owner else "user"))
        return result

    def _reply(self, owner, event):
        row = self.node.store.db.execute(
            """SELECT body FROM events WHERE owner=? AND peer=? AND thread=?
               AND json_extract(body,'$.replyTo')=? ORDER BY seq DESC LIMIT 1""",
            (owner, event.sender, event.threadId, event.eventId),
        ).fetchone()
        if not row:
            return None
        try:
            return Event.model_validate_json(row["body"])
        except ValueError:
            return None

    def _artifacts(self, event, request):
        artifact = event_artifact(event, base_url=self._base_url(request) + f"/a2a/{event.to.split('/', 1)[1]}")
        return [artifact] if artifact else None

    def _base_url(self, request):
        # The server binds loopback by default.  Reverse proxies can set a
        # public origin explicitly without making Link trust arbitrary headers.
        configured = request.headers.get("X-Link-A2A-Origin")
        if configured:
            try:
                parsed = urlsplit(configured)
                valid = (
                    parsed.scheme in {"http", "https"}
                    and bool(parsed.hostname)
                    and parsed.username is None
                    and parsed.password is None
                    and parsed.path in {"", "/"}
                    and not parsed.query
                    and not parsed.fragment
                )
                # Accessing .port validates an explicitly supplied port.
                if parsed.port is not None and not 1 <= parsed.port <= 65535:
                    valid = False
            except ValueError:
                valid = False
            if valid:
                return configured.rstrip("/")
        return f"{request.scheme}://{request.host}"

    def _task_view(self, agent, external_id, request):
        mapping = self.node.store.a2a_task(agent, external_id)
        target = self._target_owner(agent)
        event, delivery = self._event(target, mapping["internal_id"])
        reply = self._reply(target, event)
        response_message = event_to_message(reply, role="agent") if reply else None
        history = self._messages(target, event)
        artifacts = self._artifacts(event, request)
        if reply and (item := event_artifact(
            reply, base_url=self._base_url(request) + f"/a2a/{agent}"
        )):
            artifacts = (artifacts or []) + [item]
        if mapping["kind"] == "task":
            row = self.node.store.task(target, mapping["internal_id"])
            task = task_from_store(
                external_id,
                mapping["context"],
                row["status"],
                event=event,
                artifacts=artifacts,
                message=response_message,
                history=history,
                metadata={
                    "link.nodeId": self.node.cfg.nodeId,
                    "link.agentId": agent,
                    "link.eventId": event.eventId,
                    "link.delivery": delivery,
                    "link.version": row["version"],
                },
            )
            return task, event, reply

        # A regular A2A message uses the same Work timeline but has no local
        # task row.  A reply is the completion signal, while an unacknowledged
        # delivery stays submitted and can be queried without a timeout.
        if reply:
            status = "completed" if reply.kind in {"message", "result"} else "input-required"
        elif delivery in {"rejected", "expired", "unknown", "revoked"}:
            status = "failed"
        else:
            status = "submitted"
        task = task_from_store(
            external_id,
            mapping["context"],
            status,
            event=event,
            artifacts=artifacts,
            message=response_message,
            history=history,
            metadata={
                "link.nodeId": self.node.cfg.nodeId,
                "link.agentId": agent,
                "link.eventId": event.eventId,
                "link.delivery": delivery,
            },
        )
        return task, event, reply

    def _card(self, request, name, agent):
        adapter = agent.runner.adapter if agent.runner else None
        provider = agent.runner.kind if agent.runner else "unconfigured"
        skills = sorted({skill for values in agent.contacts.values() for skill in values})
        skills = skills or ["work"]
        card = AgentCard(
            name=f"{self.node.cfg.nodeId}/{name}",
            description=f"Link Node Agent backed by {provider}",
            url=f"{self._base_url(request)}/a2a/{name}",
            version=self.node.node_status()["version"],
            capabilities={"streaming": True, "pushNotifications": False, "stateTransitionHistory": True},
            defaultInputModes=["text"],
            defaultOutputModes=["text", "file"],
            skills=[
                {
                    "id": skill,
                    "name": skill,
                    "description": f"Authorized Link work capability: {skill}",
                    "tags": [provider, adapter or provider],
                }
                for skill in skills
            ],
            metadata={
                "link.nodeId": self.node.cfg.nodeId,
                "link.agentId": name,
                "link.protocol": "link.a2a.v1",
                "link.transport": "link.device.v1/linkhub.case.v1",
                "link.adapter": adapter_descriptor(adapter) if adapter else None,
            },
        )
        return card.model_dump(exclude_none=True)

    async def _send(self, request, agent, params):
        raw = params.get("message")
        if not isinstance(raw, dict):
            raise ValueError("message is required")
        message = A2AMessage.model_validate(raw)
        if message.role != "user":
            raise ValueError("message.role must be user")
        text = message_text(message)
        metadata = params.get("metadata") if isinstance(params.get("metadata"), dict) else {}
        link_meta = metadata.get("link") if isinstance(metadata.get("link"), dict) else {}
        capability = link_meta.get("capability") or metadata.get("link.capability")
        if capability is not None and (not isinstance(capability, str) or not capability):
            raise ValueError("invalid link.capability")
        reply_to = link_meta.get("replyTo") or metadata.get("link.replyTo")
        case_id = None
        if reply_to:
            try:
                prior = self.node.store.a2a_task(agent, str(reply_to))
                reply_to = prior["internal_id"]
                case_id = self.node.store.task(self._target_owner(agent), reply_to)["id"]
            except ValueError:
                raise ValueError("unknown link.replyTo") from None
        external_context = message.contextId or link_meta.get("contextId") or message.messageId
        context = link_id(external_context, "ctx")
        thread = self.node.store.a2a_context(agent, external_context, context)
        owner_name = self._owner(metadata)
        owner = f"{self.node.cfg.nodeId}/{owner_name}"
        target = self._target_owner(agent)
        external_id = message.taskId or f"task-{link_id(message.messageId, 'msg')}"
        client_key = f"a2a-{link_id(message.messageId, 'req')}"
        kind = "request_task" if capability else "message"
        ttl = link_meta.get("ttl", 3600)
        if type(ttl) is not int or not 1 <= ttl <= 604800:
            raise ValueError("invalid link.ttl")
        result = self.node.store.send(
            owner,
            target,
            text,
            kind=kind,
            threadId=thread,
            caseId=case_id,
            replyTo=reply_to,
            capability=capability,
            ttl=ttl,
            clientRequestId=client_key,
        )
        self.node.store.a2a_bind_task(agent, external_id, result["eventId"], external_context, kind)
        task, _, _ = self._task_view(agent, external_id, request)
        return {"task": task.model_dump(exclude_none=True)}

    async def _dispatch(self, request, packet):
        if not isinstance(packet, dict) or packet.get("jsonrpc") != RPC_VERSION:
            raise ValueError("invalid JSON-RPC request")
        ident = packet.get("id")
        if not isinstance(ident, (str, int)):
            raise ValueError("invalid JSON-RPC id")
        method = packet.get("method")
        params = packet.get("params") or {}
        if not isinstance(method, str) or not isinstance(params, dict):
            raise ValueError("invalid JSON-RPC request")
        agent, _ = self._agent(request)
        if method == "message/send":
            return await self._send(request, agent, params)
        if method == "tasks/get":
            external_id = params.get("id") or params.get("taskId")
            if not isinstance(external_id, str):
                raise ValueError("task id is required")
            task, _, _ = self._task_view(agent, external_id, request)
            return {"task": task.model_dump(exclude_none=True)}
        if method == "tasks/cancel":
            external_id = params.get("id") or params.get("taskId")
            if not isinstance(external_id, str):
                raise ValueError("task id is required")
            mapping = self.node.store.a2a_task(agent, external_id)
            if mapping["kind"] != "task":
                raise ValueError("a message cannot be canceled as a task")
            target = self._target_owner(agent)
            row = self.node.store.task(target, mapping["internal_id"])
            self.node.store.cancel(target, mapping["internal_id"], row["version"], notify_optional=True)
            task, _, _ = self._task_view(agent, external_id, request)
            return {"task": task.model_dump(exclude_none=True)}
        raise LookupError(method)

    async def card(self, request):
        agent, data = self._agent(request)
        return web.json_response(self._card(request, agent, data), headers=HEADERS)

    @web.middleware
    async def guard(self, request, handler):
        try:
            if request.path.endswith("/.well-known/agent-card.json"):
                return await handler(request)
            auth = request.headers.get("Authorization", "")
            token = auth[7:] if auth.startswith("Bearer ") else ""
            if not token or not hmac.compare_digest(token, self.token):
                return web.json_response({"error": "unauthorized"}, status=401, headers=HEADERS)
            return await handler(request)
        except web.HTTPException:
            raise
        except ValidationError as exc:
            log.info("A2A validation rejected (%s)", type(exc).__name__)
            return web.json_response(_error(None, ERROR_PARAMS), status=400, headers=HEADERS)
        except (ValueError, TypeError, KeyError) as exc:
            log.info("A2A request rejected (%s)", type(exc).__name__)
            return web.json_response(_error(None, ERROR_PARAMS), status=400, headers=HEADERS)

    async def rpc(self, request):
        try:
            packet = await request.json(loads=json.loads)
        except (ValueError, TypeError):
            return web.json_response(_error(None, ERROR_INVALID_REQUEST), status=400, headers=HEADERS)
        ident = packet.get("id") if isinstance(packet, dict) else None
        if isinstance(packet, dict) and packet.get("method") == "message/stream":
            return await self.stream(request, packet)
        try:
            result = await self._dispatch(request, packet)
        except LookupError:
            return web.json_response(_error(ident, ERROR_METHOD), status=400, headers=HEADERS)
        except NotImplementedError:
            return web.json_response(_error(ident, ERROR_UNAVAILABLE), status=501, headers=HEADERS)
        except (ValidationError, ValueError, TypeError, KeyError):
            return web.json_response(_error(ident, ERROR_PARAMS), status=400, headers=HEADERS)
        except (OSError, asyncio.TimeoutError):
            return web.json_response(_error(ident, ERROR_UNAVAILABLE), status=503, headers=HEADERS)
        return web.json_response(_success(ident, result), headers=HEADERS)

    async def stream(self, request, packet=None):
        """Stream a submitted task and its eventual Link reply as SSE."""
        try:
            packet = packet or await request.json(loads=json.loads)
            if not isinstance(packet, dict) or packet.get("jsonrpc") != RPC_VERSION:
                raise ValueError("invalid JSON-RPC request")
            ident = packet.get("id")
            agent, _ = self._agent(request)
            initial = await self._send(request, agent, packet.get("params") or {})
            task_id = initial["task"]["id"]
        except (ValidationError, ValueError, TypeError, KeyError):
            return web.json_response(_error(packet.get("id") if isinstance(packet, dict) else None, ERROR_PARAMS), status=400, headers=HEADERS)
        response = web.StreamResponse(headers={**HEADERS, "Content-Type": "text/event-stream"})
        await response.prepare(request)
        try:
            await response.write(("data: " + json.dumps(_success(ident, initial), ensure_ascii=False) + "\n\n").encode())
            for _ in range(120):
                task, _, _ = self._task_view(agent, task_id, request)
                await response.write(("data: " + json.dumps(status_event(task), ensure_ascii=False) + "\n\n").encode())
                if task.status.state in {"completed", "failed", "canceled", "rejected"}:
                    break
                await asyncio.sleep(0.5)
        except (ConnectionError, asyncio.CancelledError):
            pass
        return response

    async def artifact(self, request):
        agent, _ = self._agent(request)
        ident = request.match_info.get("attachment")
        owner = self._target_owner(agent)
        row = self.node.store.attachments.row(owner, ident)
        if row["state"] != "ready" or not row["path"]:
            raise web.HTTPNotFound()
        # Only expose attachments that occur in the Agent's own event log.
        found = self.node.store.db.execute(
            "SELECT 1 FROM events WHERE owner=? AND json_extract(body,'$.attachments') LIKE ? LIMIT 1",
            (owner, f'%"id": "{ident}"%'),
        ).fetchone()
        if not found:
            raise web.HTTPNotFound()
        return web.FileResponse(
            Path(row["path"]),
            headers={
                **HEADERS,
                "Content-Type": row["mime"],
                "Content-Disposition": f'attachment; filename="{row["name"].replace(chr(34), "")}"',
            },
        )

    async def run(self, port):
        app = web.Application(middlewares=[self.guard], client_max_size=2 * 1024 * 1024)
        app.router.add_get("/a2a/{agent}/.well-known/agent-card.json", self.card)
        app.router.add_get("/a2a/{agent}/agent-card", self.card)
        app.router.add_get("/a2a/{agent}/artifacts/{attachment}", self.artifact)
        app.router.add_post("/a2a/{agent}", self.rpc)
        app.router.add_post("/a2a/{agent}/", self.rpc)
        app.router.add_post("/a2a/{agent}/stream", self.stream)
        self._runner = web.AppRunner(app, access_log=None, shutdown_timeout=1, handler_cancellation=True)
        await self._runner.setup()
        try:
            site = web.TCPSite(self._runner, "127.0.0.1", port)
            await site.start()
            self.host = f"127.0.0.1:{self._runner.addresses[0][1]}"
            save(self.url_file, f"http://{self.host}/a2a\n".encode())
            log.info("Local A2A Gateway ready at %s", self.url_file)
            await asyncio.Future()
        finally:
            self.url_file.unlink(missing_ok=True)
            await self._runner.cleanup()
