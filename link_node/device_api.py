"""The link.device.v1 user surface. No owner, runner, MCP or node RPC passthrough."""

import asyncio
import hashlib
import json

from . import _protocol as rpc
from .model import Model


def response(ident, result):
    return {"jsonrpc": rpc.RPC_VERSION, "id": ident, "result": result}


def error(ident, detail):
    return {"jsonrpc": rpc.RPC_VERSION, "id": ident, "error": detail.copy()}


class Session:
    """The binding determines the actor. Reject extra fields, including role or sender."""

    def __init__(self, node, binding):
        self.node = node
        self.binding = binding
        self.name = binding["owner"]
        self.address = f"{node.cfg.nodeId}/{self.name}"
        self.subscribed = False
        self.previous = None

    def version(self):
        row = self.node.store.db.execute(
            "SELECT revision FROM revisions WHERE owner=?", (self.address,)
        ).fetchone()
        return (row[0] if row else 0, self.node.management.identity(self.name))

    def dispatch(self, request):
        method, args = request.method, request.params
        management = self.node.management
        if method in {rpc.SYNC_SNAPSHOT, rpc.EVENTS_SUBSCRIBE}:
            Model.model_validate(args)
            version = self.version()
            if method == rpc.EVENTS_SUBSCRIBE:
                self.subscribed = True
                self.previous = version
            return version[1] | {"writable": bool(self.binding["writable"])}
        if method in {rpc.MESSAGE_LIST, rpc.CASE_GET}:
            model = rpc.MessageList if method == rpc.MESSAGE_LIST else rpc.CaseGet
            query = model.model_validate(args)
            while True:
                if isinstance(query, rpc.MessageList):
                    page = management.history(self.name, query.peer, query.limit, query.before)
                else:
                    page = self.node.store.read(self.address, **query.model_dump())
                # Text length is limited in characters. Transport limits are in bytes.
                if len(json.dumps(page, ensure_ascii=False).encode()) < rpc.LIMIT - 512:
                    return page
                if query.limit == 1:
                    raise ValueError("oversized result")
                query.limit //= 2
        if method in {rpc.MESSAGE_SEND, rpc.TASK_CREATE}:
            if not self.binding["writable"]:
                raise PermissionError()
            model = rpc.TaskCreate if method == rpc.TASK_CREATE else rpc.MessageSend
            outgoing = model.model_validate(args)
            key = hashlib.sha256(
                (self.binding["slot"] + "/" + outgoing.clientRequestId).encode()
            ).hexdigest()
            return management.send(self.name, outgoing, "device-" + key)
        raise NotImplementedError()

    def reply(self, packet):
        try:
            req = rpc.Request.model_validate(packet)
        except ValueError:
            return error(None, rpc.INVALID_REQUEST)
        try:
            return response(req.id, self.dispatch(req))
        except NotImplementedError:
            return error(req.id, rpc.METHOD_NOT_FOUND)
        except PermissionError:
            return error(req.id, rpc.READ_ONLY)
        except (ValueError, TypeError, KeyError):
            return error(req.id, rpc.INVALID_PARAMS)

    async def run(self, channel):
        incoming = asyncio.create_task(channel.read())
        try:
            while True:
                done, _ = await asyncio.wait([incoming], timeout=0.5 if self.subscribed else None)
                if not self.node.devices.authorized(self.binding):
                    return
                if done:
                    await channel.send(self.reply(incoming.result()))
                    incoming = asyncio.create_task(channel.read())
                if self.subscribed:
                    version = self.version()
                    if version != self.previous:
                        self.previous = version
                        await channel.send(
                            {"jsonrpc": rpc.RPC_VERSION, "method": rpc.SYNC_CHANGED, "params": {}}
                        )
        finally:
            incoming.cancel()
            await asyncio.gather(incoming, return_exceptions=True)
