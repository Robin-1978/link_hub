"""Transient decisions from native sessions. Only a bound phone can reply once."""

import asyncio
import json
import logging
import re
from contextlib import nullcontext
from weakref import WeakValueDictionary

from websockets.exceptions import WebSocketException

from .events import new_id

log = logging.getLogger(__name__)


def label(item, key):
    return "\n".join(filter(None, [item[key], item.get("description")]))


class Prompt:
    def __init__(self, detail, submit, fields=()):
        self.data = {
            "id": new_id(),
            "detail": detail,
            "kind": "question" if fields else "permission",
            "fields": [],
        }
        self.submit = submit
        self.keys = {}
        self.busy = False
        if len(fields) > 8:
            raise ValueError("unsupported form")
        for field in fields:
            kind = field.get("type", "string")
            key = field["key"]
            if (
                key in self.keys
                or field.get("hidden")
                or field.get("when")
                or kind not in ("string", "boolean", "multiselect")
            ):
                raise ValueError("unsupported field")
            opts = field.get("options") or []
            names = [label(o, "label") for o in opts]
            values = [o.get("value", o["label"]) for o in opts]
            if kind == "boolean":
                names, values = ["是", "否"], [True, False]
            if len(set(names)) != len(names) or len(names) > 32:
                raise ValueError("ambiguous options")
            self.keys[key] = values
            self.data["fields"].append(
                {
                    "label": label(field, "title") if field.get("title") else key,
                    "options": names,
                    "multiple": kind == "multiselect",
                    "custom": kind == "string" and (not opts or bool(field.get("custom"))),
                }
            )
        if len(json.dumps(self.data, ensure_ascii=False).encode()) > 16384:
            raise ValueError("use desktop")

    def validate(self, query):
        if self.busy or query.prompt != self.data["id"]:
            raise ValueError("expired request")
        answers = query.answers
        if not self.keys:
            if answers is not None or query.decision not in ("allowOnce", "deny"):
                raise ValueError("expected a one-time decision")
            return query.decision == "allowOnce"
        if query.decision != "answer" or not answers or len(answers) != len(self.keys):
            raise ValueError("incomplete answer")
        result = {}
        for i, (name, values) in enumerate(self.keys.items()):
            item = answers.get(str(i))
            field = self.data["fields"][i]
            if field["custom"] and isinstance(item, str) and item.strip() and len(item) <= 2048:
                result[name] = item
            elif (
                isinstance(item, list)
                and item
                and (field["multiple"] or len(item) == 1)
                and all(type(n) is int and 0 <= n < len(values) for n in item)
                and len(set(item)) == len(item)
            ):
                result[name] = [values[n] for n in item] if field["multiple"] else values[item[0]]
            else:
                raise ValueError("invalid answer")
        return result


def codex_prompt(client, message):
    params = message["params"]
    if params.get("threadId") != client.ident or "id" not in message:
        return None

    async def submit(answer, check):
        if isinstance(answer, bool):
            result = {"decision": "accept" if answer else "decline"}
        else:
            result = {"answers": {k: {"answers": [v]} for k, v in answer.items()}}
        check()
        await client.ws.send(json.dumps({"id": message["id"], "result": result}))

    if message["method"] == "item/commandExecution/requestApproval":
        choices = params.get("availableDecisions") or ["accept", "decline"]
        if (
            not params.get("command")
            or not params.get("cwd")
            or params.get("additionalPermissions")
            or params.get("networkApprovalContext")
            or params.get("kind") not in (None, "command")
            or not all(k in choices for k in ("accept", "decline"))
        ):
            return None
        return Prompt(
            "\n\n".join(
                filter(
                    None,
                    [
                        "运行命令",
                        params["command"],
                        "工作目录\n" + params["cwd"],
                        params.get("reason"),
                    ],
                )
            ),
            submit,
        )
    if message["method"] == "item/tool/requestUserInput" and params.get("questions"):
        if any(q.get("isSecret") for q in params["questions"]):
            return None
        return Prompt(
            "请选择或填写答案",
            submit,
            [
                {
                    "key": q["id"],
                    "title": q["question"],
                    "options": q.get("options"),
                    "custom": q.get("isOther"),
                }
                for q in params["questions"]
            ],
        )
    return None


def opencode_prompt(client, kind, item):
    if item.get("sessionID") != client.ident or not re.fullmatch(r"[a-zA-Z0-9_-]+", item["id"]):
        return None
    path = client.path + "/" + kind

    async def submit(answer, check):
        if item not in await client.get(path):
            raise ValueError("request changed")
        payload = (
            {"decision": "once" if answer else "reject"}
            if kind == "permission"
            else {"answer": answer}
        )
        check()
        await client.post(path + "/" + item["id"] + "/reply", payload)

    if kind == "permission" and item.get("resources"):
        return Prompt(
            "\n\n".join(
                filter(
                    None,
                    [
                        item["action"],
                        "\n".join(item["resources"]),
                        item.get("message"),
                    ],
                )
            ),
            submit,
        )
    if kind == "form" and item.get("fields"):
        return Prompt(item["title"], submit, item["fields"])
    return None


class Requests:
    """Watch recently opened sessions. Never persist native prompts, answers or commands."""

    def __init__(self, node):
        self.node = node
        self.pending = {}
        self.clients = {}
        self.ready = {}
        self.jobs = {}
        # Only mutations serialize. A strong reference during a read also
        # keeps the watcher from being pruned until that request finishes.
        self.locks = WeakValueDictionary()
        self.revision = 0
        self._pending_ids = ()

    def active(self, share):
        ready = self.ready.get(share)
        if ready is None or ready.is_set():
            return getattr(self.clients.get(share), "live_active", None)
        return None

    def update_revision(self):
        pending = tuple(
            sorted(
                (share, prompt.data["id"])
                for share, prompts in self.pending.items()
                for prompt in prompts.values()
            )
        )
        live = tuple(
            sorted(
                (share, getattr(client, "live_revision", 0), self.active(share))
                for share, client in self.clients.items()
            )
        )
        current = (pending, live)
        if current != self._pending_ids:
            self._pending_ids = current
            self.revision += 1

    def get(self, share):
        return next(iter(self.pending.get(share, {}).values()), None)

    async def reply(self, query, check):
        prompt = self.get(query.share)
        if not prompt:
            raise ValueError("request no longer pending")
        answer = prompt.validate(query)
        prompt.busy = True

        def current():
            check()
            if self.get(query.share) is not prompt:
                raise ValueError("request changed")

        try:
            await prompt.submit(answer, current)
        finally:
            items = self.pending.get(query.share, {})
            for key in list(items):
                if items[key] is prompt:
                    del items[key]
        return {"state": "accepted"}

    def start_turn(self, share, client, turn):
        """Keep a running ACP turn reachable across phone reconnects."""
        self.clients[share] = client
        self.pending[share] = {}
        job = self.jobs[share] = asyncio.create_task(turn)

        def finished(task):
            if self.clients.get(share) is client:
                self.clients.pop(share)
                self.pending.pop(share, None)
                self.jobs.pop(share, None)
                self.update_revision()
            if not task.cancelled() and (failure := task.exception()):
                log.error("Project turn failed (%s)", type(failure).__name__)

        job.add_done_callback(finished)
        self.update_revision()

    async def watch(self, grant):
        from .project_registry import PROVIDERS

        share = grant["id"]
        while True:
            try:
                async with PROVIDERS[grant["provider"]](grant).connect() as client:
                    items = self.pending[share] = {}
                    self.clients[share] = client
                    self.ready[share] = getattr(client, "ready", asyncio.Event())
                    await client.watch(items)
            except (
                ValueError,
                TypeError,
                OSError,
                KeyError,
                AttributeError,
                asyncio.TimeoutError,
                WebSocketException,
            ) as error:
                log.warning(
                    "native project watcher failed share=%s provider=%s error=%s detail=%s",
                    share,
                    grant["provider"],
                    type(error).__name__,
                    str(error)[:200],
                )
            finally:
                self.pending.pop(share, None)
                self.clients.pop(share, None)
                self.ready.pop(share, None)
            await asyncio.sleep(8)

    def lock(self, share):
        return self.locks.setdefault(share, asyncio.Lock())

    async def execute(self, grant, operation, *, write=False):
        """Run one project operation on its shared provider runtime.

        Native sessions reuse the watcher. A generic ACP process belongs to
        its running turn, including while the phone is disconnected.
        """

        from .project_registry import PROVIDERS

        provider = PROVIDERS[grant["provider"]]
        share = grant["id"]
        guard = self.lock(share)
        async with guard if write else nullcontext():
            if not hasattr(provider, "watch"):
                if share in self.clients:
                    return await operation(self.clients[share])
                grant["_requests"] = self
                async with provider(grant).connect() as client:
                    return await operation(client)
            client = await self.ensure(grant)
            if client is None:
                raise asyncio.TimeoutError("provider runtime is not ready")
            if getattr(client, "closed", False):
                raise ConnectionError("provider runtime closed")
            if write:
                return await operation(client)
            # Bound only local reads. Leave room for watcher startup (12s)
            # within the phone's 60s RPC budget. Never time out a model turn.
            return await asyncio.wait_for(operation(client), 30)

    async def ensure(self, grant):
        from .project_registry import PROVIDERS

        if not hasattr(PROVIDERS[grant["provider"]], "watch"):
            return None
        share = grant["id"]
        if share not in self.jobs:
            self.jobs[share] = asyncio.create_task(self.watch(grant))

        async def wait_for_runtime():
            while True:
                client = self.clients.get(share)
                ready = self.ready.get(share)
                if client is not None and (ready is None or ready.is_set()):
                    return client
                job = self.jobs.get(share)
                if job is None or job.done():
                    return None
                await asyncio.sleep(0.01)

        try:
            # This is a connection-start budget only. A running Agent turn is
            # never bounded by this wait and remains visible through the same
            # runtime once it is ready.
            client = await asyncio.wait_for(wait_for_runtime(), 12)
        except asyncio.TimeoutError:
            return None
        if client is not None and getattr(client, "closed", False):
            return None
        return client

    async def run(self):
        from .projects import recent_sessions

        jobs = self.jobs
        try:
            while True:
                if jobs:
                    db = self.node.store.db
                    active = {
                        row["id"]
                        for (device,) in db.execute(
                            "SELECT id FROM devices WHERE admin=1 AND writable=1"
                        )
                        for row in recent_sessions(db, device, self)
                    }
                    for key in jobs.keys() - active:
                        if key in self.locks:
                            continue
                        job = jobs.pop(key, None)
                        if not job:
                            continue
                        job.cancel()
                        await asyncio.gather(job, return_exceptions=True)
                        self.locks.pop(key, None)
                self.update_revision()
                await asyncio.sleep(1)
        finally:
            for job in list(jobs.values()):
                job.cancel()
            await asyncio.gather(*jobs.values(), return_exceptions=True)
            self.jobs.clear()
            self.locks.clear()
