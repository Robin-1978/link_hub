"""Device sessions. Only locally issued admin bindings may act across identities."""

import asyncio
import base64
import hashlib
import json

from . import _protocol as rpc
from . import development, projects
from .attachment_store import AttachmentCapacityError
from .catalog import Catalog
from .config import DEFAULT_STUN
from .model import Model
from .revisions import admin_revision, identity_revision
from .version import NODE_VERSION


def response(ident, result):
    return {"jsonrpc": rpc.RPC_VERSION, "id": ident, "result": result}


def error(ident, detail):
    return {"jsonrpc": rpc.RPC_VERSION, "id": ident, "error": detail.copy()}


class Session:
    """Every privilege comes from the stored binding, never from the phone."""

    def __init__(self, node, binding):
        self.node = node
        self.binding = binding
        self.name = binding["owner"]
        # SQLite Row membership tests values, so check its column names.
        self.admin = "admin" in tuple(binding.keys()) and bool(binding["admin"])
        self.address = f"{node.cfg.nodeId}/{self.name}"
        self.subscribed = False
        self.previous = None
        self.notified = {}
        self.catalog = None

    def identity(self, name):
        view = self.node.management.identity(name)
        cfg = self.node.cfg
        if self.admin and (kind := development.provider(cfg.agents[name])):
            view["provider"] = kind
        store = self.node.store
        source = store.db.execute("SELECT id FROM sync_source").fetchone()[0]
        # Discard stale device cursors after database replacement or ACL changes.
        scope = [
            source,
            view["self"],
            sorted(cfg.agents[name].contacts),
            {room: sorted(cfg.rooms[room]) for room in view["rooms"]},
        ]
        view["sync"] = {
            "scope": hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest(),
            "revision": store.device_revision(view["self"]),
        }
        if self.admin and self.binding["writable"] and not view["human"]:
            # Reuse the subscribed snapshot until this identity's messages or ACL change.
            previous = self.previous[1]["admin"]["identities"] if self.previous else ()
            old = next((i for i in previous if i["sync"] == view["sync"]), None)
            if old is not None:
                if "workSummary" in old:
                    view["workSummary"] = old["workSummary"]
            elif items := store.work_items(view["self"]):
                focus = items[0]
                focus.pop("title")
                view["workSummary"] = {"item": focus, "total": len(items)}
        return view

    def version(self):
        if self.admin:
            if self.binding["writable"]:
                development.ensure_admin_sources(self.node, self.binding["id"])
            management = self.node.management
            view = self.identity(self.name)
            view["admin"] = {
                "identities": [self.identity(name) for name in self.node.cfg.agents],
                "membership": self.node.membership.state,
                "pairing": {k: v for k, v in management.pairing.state.items() if k != "code"},
                "devices": self.node.devices.state()["bindings"],
                "attachments": self.node.store.attachments.stats(),
            }
            if self.binding["writable"]:
                if routes := self.node.store.collaborations.list():
                    view["admin"]["collaborations"] = routes
                granted = projects.shares(
                    self.node.store.db, self.binding["id"], self.node.requests
                )
                view["admin"]["developmentSources"] = development.sources(
                    self.node.store.db, self.binding["id"]
                )
                if granted:
                    view["admin"]["development"] = granted
            identity_revisions = self._identity_revisions(view)
            return (
                (
                    admin_revision(self.node, identity_revisions),
                    self.node.requests.revision,
                ),
            ), view
        return (
            identity_revision(self.node, self.address),
            self.identity(self.name),
        )

    def _identity_revisions(self, view):
        if not self.admin:
            return {
                view["self"]: int((view.get("sync") or {}).get("revision", 0)),
            }
        return {
            item["self"]: int((item.get("sync") or {}).get("revision", 0))
            for item in (view.get("admin") or {}).get("identities", [])
        }

    def _change_params(self, current, previous):
        """Build a metadata-only hint for the device incremental synchronizer."""
        view = current[1]
        revisions = self._identity_revisions(view)
        changes = {}
        for owner, revision in revisions.items():
            before = self.notified.get(owner, 0)
            if revision == before:
                continue
            changes[owner] = {
                "revision": revision,
                "peers": self.node.store.device_changed_peers(
                    owner,
                    before if revision >= before else 0,
                ),
            }
        self.notified = revisions
        # The database write counter is useful for the legacy version tuple,
        # but it changes for ordinary messages too. Only device, management,
        # or Hub membership revisions require a complete admin snapshot.
        admin_changed = False
        if self.admin:
            # ``version`` is ``((admin_meta, request_revision), view)``.
            # Compare the admin metadata inside the nested tuple. Slicing the
            # outer tuple compares only ``request_revision`` and misses device,
            # management, membership and Agent state changes.
            prior_meta = (
                previous[0][0][1:]
                if previous and isinstance(previous[0], tuple) and isinstance(previous[0][0], tuple)
                else None
            )
            current_meta = (
                current[0][0][1:]
                if isinstance(current[0], tuple) and isinstance(current[0][0], tuple)
                else None
            )
            admin_changed = prior_meta is None or current_meta != prior_meta
        return {
            "changes": changes,
            "admin": admin_changed,
        }

    def actor(self, name):
        if name is None:
            return self.name
        if not self.admin or name not in self.node.cfg.agents:
            raise PermissionError()
        return name

    async def dispatch(self, request):
        method, args = request.method, request.params
        management = self.node.management
        operations = {
            rpc.DEVELOPMENT_LIST: rpc.DevelopmentList,
            rpc.DEVELOPMENT_FOLDERS: rpc.DevelopmentFolders,
            rpc.DEVELOPMENT_OPEN: rpc.DevelopmentOpen,
            rpc.DEVELOPMENT_CREATE: rpc.DevelopmentCreate,
            rpc.DEVELOPMENT_READ: rpc.DevelopmentRead,
            rpc.DEVELOPMENT_MODELS: rpc.DevelopmentModels,
            rpc.DEVELOPMENT_SEND: rpc.DevelopmentSend,
            rpc.DEVELOPMENT_INTERRUPT: rpc.DevelopmentInterrupt,
            rpc.DEVELOPMENT_REPLY: rpc.DevelopmentReply,
            rpc.ATTACHMENT_PUT: rpc.AttachmentPut,
            rpc.ATTACHMENT_READ: rpc.AttachmentRead,
        }
        if method in operations:
            if method == rpc.ATTACHMENT_PUT:
                if not self.binding["writable"]:
                    raise PermissionError()
                query = operations[method].model_validate(args)
                try:
                    data = base64.b64decode(query.data, validate=True)
                except (ValueError, TypeError):
                    raise ValueError("invalid attachment data") from None
                return self.node.store.attachments.stage(
                    self.address,
                    query.model_dump(exclude={"offset", "data", "complete"}),
                    query.offset,
                    data,
                    query.complete,
                )
            if method == rpc.ATTACHMENT_READ:
                query = operations[method].model_validate(args)
                return await self.node.read_attachment(
                    self.address, query.id, query.offset, query.limit
                )
            if not self.admin or not self.binding["writable"]:
                raise PermissionError()
            query = operations[method].model_validate(args)
            if hasattr(query, "share"):
                return await projects.dispatch(self.node, self.binding["id"], query)
            if self.catalog is None:
                self.catalog = Catalog(self.node, self.binding["id"])
            try:
                return await self.catalog.dispatch(query)
            except PermissionError:
                raise
            except (RuntimeError, *projects.UNAVAILABLE):
                raise ValueError("native client unavailable") from None
        if method == rpc.ADMIN_ACTION:
            if not self.admin or not self.binding["writable"]:
                raise PermissionError()
            action = rpc.AdminAction.model_validate(args)
            if action.operation == "device-revoke" and action.data.get("id") == self.binding["id"]:
                raise ValueError("use local recovery to revoke this device")
            return await management.local_action(action.operation, json.dumps(action.data).encode())
        if method in {rpc.SYNC_SNAPSHOT, rpc.EVENTS_SUBSCRIBE}:
            Model.model_validate(args)
            version = self.version()
            if method == rpc.EVENTS_SUBSCRIBE:
                self.subscribed = True
                self.previous = version
                self.notified = self._identity_revisions(version[1])
            snapshot = version[1] | {
                "writable": bool(self.binding["writable"]),
                "threads": True,
                "nodeVersion": NODE_VERSION,
            }
            policy = self.node.cfg.routing
            if policy.devices:
                snapshot["p2p"] = "cloudflare" if policy.stun == DEFAULT_STUN else "host"
            return snapshot
        if method == rpc.SYSTEM_SNAPSHOT:
            if not self.admin:
                raise PermissionError()
            Model.model_validate(args)
            return self.node.system_resources()
        if method == rpc.AUDIT_LIST:
            if not self.admin:
                raise PermissionError()
            query = rpc.AuditList.model_validate(args)
            return self.node.store.audit_log(after=query.after, limit=query.limit)
        if method == rpc.WORK_LIST:
            if not self.admin or not self.binding["writable"]:
                raise PermissionError()
            query = rpc.WorkList.model_validate(args)
            agent = self.actor(query.agent)
            if self.node.cfg.agents[agent].human:
                raise PermissionError()
            items = self.node.store.work_items(f"{self.node.cfg.nodeId}/{agent}")
            end = query.offset + query.limit
            return {"items": items[query.offset:end], "more": end < len(items)}
        if method == rpc.THREAD_LIST:
            query = rpc.ThreadList.model_validate(args)
            return management.threads(
                self.actor(query.asIdentity), query.peer, query.limit, query.before
            )
        pages = {
            rpc.MESSAGE_LIST: rpc.MessageList,
            rpc.CASE_GET: rpc.CaseGet,
            rpc.MESSAGE_SYNC: rpc.MessageSync,
        }
        if method in pages:
            query = pages[method].model_validate(args)
            name = self.actor(query.asIdentity)
            while True:
                if isinstance(query, rpc.MessageSync):
                    page = management.history(
                        name, query.peer, query.limit, sync=True, after=query.after
                    )
                elif isinstance(query, rpc.MessageList):
                    page = management.history(
                        name, query.peer, query.limit, query.before, query.threadId
                    )
                else:
                    page = self.node.store.read(
                        f"{self.node.cfg.nodeId}/{name}", **query.model_dump(exclude={"asIdentity"})
                    )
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
            return management.send(self.actor(outgoing.asIdentity), outgoing, "device-" + key)
        raise NotImplementedError()

    async def reply(self, packet):
        try:
            req = rpc.Request.model_validate(packet)
        except ValueError:
            return error(None, rpc.INVALID_REQUEST)
        try:
            return response(req.id, await self.dispatch(req))
        except NotImplementedError:
            return error(req.id, rpc.METHOD_NOT_FOUND)
        except PermissionError:
            return error(req.id, rpc.READ_ONLY)
        except AttachmentCapacityError:
            return error(req.id, rpc.ATTACHMENT_CAPACITY)
        except (ValueError, TypeError, KeyError, OSError, asyncio.TimeoutError):
            if req.method == rpc.ATTACHMENT_READ:
                return error(req.id, rpc.ATTACHMENT_UNAVAILABLE)
            return error(req.id, rpc.INVALID_PARAMS)

    async def run(self, routes):
        # Keep binding checks and writes on the listener, including after an
        # asynchronous operation finishes. Only slow I/O can run ahead.
        while True:
            incoming = await routes.poll(0.5 if self.subscribed else None)
            if not self.node.devices.authorized(self.binding):
                return
            if incoming:
                channel, packet = incoming
                if isinstance(packet, asyncio.Task):
                    await routes.send(channel, packet.result())
                elif packet.get("method") == rpc.DEVICE_OFFER:
                    await routes.offer(channel, packet)
                elif str(packet.get("method")).startswith("development.") or packet.get(
                    "method"
                ) == rpc.ATTACHMENT_READ:
                    if len(routes.replies) >= 32:
                        busy = {"code": -32000, "message": "too many pending requests"}
                        await routes.send(channel, error(packet.get("id"), busy))
                    else:
                        routes.replies[asyncio.create_task(self.reply(packet))] = channel
                else:
                    await routes.send(channel, await self.reply(packet))
            if self.subscribed:
                version = self.version()
                if version != self.previous:
                    previous = self.previous
                    self.previous = version
                    await routes.send(
                        routes.active,
                        {
                            "jsonrpc": rpc.RPC_VERSION,
                            "method": rpc.SYNC_CHANGED,
                            "params": self._change_params(version, previous),
                        },
                    )
