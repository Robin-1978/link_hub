"""Codex App Server adapter."""

import asyncio
import json
import logging
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path

from websockets.asyncio.client import unix_connect
from websockets.exceptions import WebSocketException

from .processes import hidden_process_kwargs
from .project_common import Entry, _queued_entries, check_project, cli, codex_display
from .project_requests import codex_prompt
from .version import NODE_VERSION

log = logging.getLogger(__name__)


class _StdioChannel:
    """Small JSONL transport for Codex App Server on Windows.

    Codex exposes the daemon over a Unix socket on Unix systems. Windows
    builds expose the same protocol through the portable stdio listener. Keep
    this wrapper compatible with the websocket object used by ``Codex`` so
    request handling and notifications share one implementation.
    """

    def __init__(self, process):
        self.process = process

    async def send(self, payload):
        if self.process.stdin is None:
            raise ConnectionError("Codex App Server stdin unavailable")
        data = payload.encode() if isinstance(payload, str) else bytes(payload)
        self.process.stdin.write(data + b"\n")
        await self.process.stdin.drain()

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.process.stdout is None:
            raise StopAsyncIteration
        line = await self.process.stdout.readline()
        if not line:
            raise StopAsyncIteration
        return line

    async def close(self):
        if self.process.returncode is not None:
            return
        self.process.terminate()
        try:
            await asyncio.wait_for(self.process.wait(), 2)
        except asyncio.TimeoutError:
            self.process.kill()
            await self.process.wait()


class Codex:
    def __init__(self, grant):
        self.grant = grant
        self.ident = grant["native"]
        self.serial = 0
        # A temporary turn can receive an approval before the persistent
        # watcher is ready. Keep a real mapping so that request handling is
        # safe in both modes.
        self.pending = {}
        self._rpc_pending = {}
        self._reader_task = None
        self._reader_done = asyncio.Event()
        self.ready = asyncio.Event()
        self.live_items = {}
        self.live_order = []
        self.live_active = False
        self.live_turn = None
        self.live_revision = 0
        self.pending_steers = {}
        self.current_model = None
        self._models = None

    async def rpc(self, method, **params):
        if self._reader_done.is_set():
            raise ConnectionError("Codex App Server connection closed")
        self.serial += 1
        ident = self.serial
        loop = asyncio.get_running_loop()
        answer = loop.create_future()
        self._rpc_pending[ident] = answer
        await self.ws.send(json.dumps({"id": ident, "method": method, "params": params}))
        try:
            return await answer
        finally:
            self._rpc_pending.pop(ident, None)

    async def queue_native(self, text, key):
        """Add a follow-up to Codex's shared, durable queue.

        The TUI ``codex queue`` command uses this same app-server method. Keep
        the submission on the watcher's connection so the daemon broadcasts
        ``thread/queue/changed`` to the IDE and Link at the same time, and
        preserve the Link request id for reconciliation after the turn starts.
        """
        await self.rpc(
            "thread/queue/add",
            threadId=self.ident,
            input=[{"type": "text", "text": text}],
            clientUserMessageId=key,
        )

    async def steer_native(self, text, key, turn_id):
        """Submit an Enter-like correction to the active Codex turn.

        Codex's TUI keeps this input in its pending-steer buffer and delivers
        it at the next tool/result boundary. It is different from
        ``thread/queue/add``, which waits for the whole turn to finish.
        """
        await self.rpc(
            "turn/steer",
            threadId=self.ident,
            expectedTurnId=turn_id,
            input=[{"type": "text", "text": text}],
            clientUserMessageId=key,
        )
        # A completion can race the RPC response. Only the acknowledged
        # current turn may contribute a preview.
        if self.live_turn == turn_id:
            self.pending_steers[key] = {"text": text, "turnId": turn_id}
            self.live_revision += 1

    async def pending_inputs(self):
        return await self.queued(), self.steer_pending()

    def steer_pending(self):
        return [
            {"text": value["text"], "clientRequestId": key}
            for key, value in self.pending_steers.items()
        ]

    def _reconcile_steers(self, entries):
        # A matching user item is sufficient. Waiting for a later tool or
        # assistant item would display the same input in two places.
        for role, _, metadata in entries:
            if role == "user":
                self.pending_steers.pop(metadata.get("clientRequestId"), None)

    async def _read_loop(self):
        try:
            async for raw in self.ws:
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                ident = data.get("id")
                if ident in self._rpc_pending and "method" not in data:
                    answer = self._rpc_pending[ident]
                    if not answer.done():
                        if "error" in data:
                            answer.set_exception(ValueError("Codex rejected the request"))
                        elif "result" in data:
                            answer.set_result(data["result"])
                        else:
                            answer.set_exception(ValueError("Codex returned an invalid response"))
                elif "method" in data:
                    self.event(data)
        except asyncio.CancelledError:
            raise
        except (ConnectionError, OSError, WebSocketException):
            pass
        except (ValueError, TypeError, KeyError, AttributeError, IndexError) as error:
            log.warning(
                "Codex App Server reader failed error=%s detail=%s",
                type(error).__name__,
                str(error)[:200],
            )
        finally:
            self._reader_done.set()
            for answer in tuple(self._rpc_pending.values()):
                if not answer.done():
                    answer.set_exception(ConnectionError("Codex App Server connection closed"))

    @asynccontextmanager
    async def connect(self):
        if os.name == "nt":
            # ``daemon version`` returns a Unix socket path on Unix. The
            # Windows daemon endpoint is not consumable by Python's asyncio
            # Unix-socket API, so use Codex's cross-platform stdio listener
            # against the same CODEX_HOME and persisted state database.
            env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("OPENCODE_SERVER_URL", "OPENCODE_SERVER")
            }
            env.setdefault("CODEX_HOME", str(Path.home() / ".codex"))
            process = await asyncio.create_subprocess_exec(
                self.grant["executable"],
                "app-server",
                "--listen",
                "stdio://",
                cwd=self.grant["directory"],
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                **hidden_process_kwargs(),
            )
            self.ws = _StdioChannel(process)
            self._reader_done.clear()
            self._reader_task = asyncio.create_task(self._read_loop())
            try:
                await self.rpc(
                    "initialize",
                    clientInfo={"name": "link_node", "title": "Link", "version": NODE_VERSION},
                    capabilities={"experimentalApi": True},
                )
                await self.ws.send(json.dumps({"method": "initialized"}))
                yield self
            finally:
                self._reader_task.cancel()
                await asyncio.gather(self._reader_task, return_exceptions=True)
                self._reader_task = None
                await self.ws.close()
            return

        daemon = await cli(self.grant, "app-server", "daemon", "version")
        if daemon["status"] != "running":
            raise ValueError("Codex app server not running")
        async with unix_connect(
            path=daemon["socketPath"],
            uri="ws://localhost",
            open_timeout=3,
            close_timeout=0.4,
            max_size=16 * 1024 * 1024,
        ) as self.ws:
            self._reader_done.clear()
            self._reader_task = asyncio.create_task(self._read_loop())
            await self.rpc(
                "initialize",
                clientInfo={"name": "link_node", "title": "Link", "version": NODE_VERSION},
                capabilities={"experimentalApi": True},
            )
            await self.ws.send(json.dumps({"method": "initialized"}))
            try:
                yield self
            finally:
                self._reader_task.cancel()
                await asyncio.gather(self._reader_task, return_exceptions=True)
                self._reader_task = None

    async def entries(self):
        cursor = None
        while True:
            page = await self.rpc(
                "thread/list",
                useStateDbOnly=True,
                archived=False,
                limit=100,
                cursor=cursor,
                sortKey="updated_at",
                sourceKinds=["cli", "vscode", "appServer"],
            )
            for item in page["data"]:
                if any(
                    item.get(k)
                    for k in ("archived", "ephemeral", "parentThreadId", "attachedToThreadId")
                ):
                    continue
                if item.get("canAcceptDirectInput") is False:
                    continue
                # Unnamed threads can have private prompts in preview. Never use those as titles.
                yield Entry(item["cwd"], item["id"], item.get("name"), item["updatedAt"])
            after = page.get("nextCursor")
            if not after or after == cursor:
                break
            cursor = after

    async def start(self, text, key, check):
        check()
        info = (await self.rpc("thread/start", cwd=self.grant["directory"], ephemeral=False))[
            "thread"
        ]
        check_project(self.grant, info["cwd"])
        check()
        # A fresh thread isn't resumable until the first turn. Use the same connection.
        await self.rpc(
            "turn/start",
            threadId=info["id"],
            input=[{"type": "text", "text": text}],
            clientUserMessageId=key,
        )
        return info["id"]

    @staticmethod
    def _model_item(item):
        ident = item.get("id") or item.get("model")
        if not isinstance(ident, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._:/#-]{0,191}", ident
        ):
            return None
        efforts = []
        for value in item.get("supportedReasoningEfforts") or []:
            if isinstance(value, dict):
                value = value.get("reasoningEffort") or value.get("effort")
            if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}", value):
                efforts.append(value)
        result = {
            "id": ident,
            "title": str(item.get("displayName") or item.get("name") or ident)[:120],
        }
        if efforts:
            result["efforts"] = efforts[:16]
        default = item.get("defaultReasoningEffort")
        if isinstance(default, str) and default in efforts:
            result["defaultEffort"] = default
        return result

    async def models(self):
        if self._models is not None:
            return {
                "models": self._models,
                **({"current": self.current_model} if self.current_model else {}),
            }
        result = await self.rpc("model/list", limit=100, includeHidden=False)
        items = result.get("data", []) if isinstance(result, dict) else result
        models = []
        for item in items or []:
            if isinstance(item, dict) and not item.get("hidden"):
                model = self._model_item(item)
                if model:
                    models.append(model)
        self._models = models
        return {"models": models, **({"current": self.current_model} if self.current_model else {})}

    async def queued(self):
        items = []
        params = {"threadId": self.ident, "limit": 100}
        while True:
            page = await self.rpc("thread/queue/list", **params)
            items.extend(page.get("data") or [])
            cursor = page.get("nextCursor")
            if not cursor or cursor == params.get("cursor"):
                return items
            params["cursor"] = cursor

    @staticmethod
    def queued_entries(items):
        return _queued_entries(items)

    async def _active_turn_id(self):
        if isinstance(self.live_turn, str) and self.live_turn:
            return self.live_turn
        page = await self.rpc(
            "thread/turns/list",
            threadId=self.ident,
            limit=12,
            sortDirection="desc",
            itemsView="summary",
        )
        for turn in page.get("data", []) if isinstance(page, dict) else []:
            status = turn.get("status")
            status = status.get("type") if isinstance(status, dict) else status
            if status in {"inProgress", "running", "active"}:
                ident = turn.get("id")
                if isinstance(ident, str) and ident:
                    self.live_turn = ident
                    return ident
        return None

    async def interrupt(self, start_queued=False):
        turn_id = await self._active_turn_id()
        interrupted = False
        if turn_id:
            await self.rpc("turn/interrupt", threadId=self.ident, turnId=turn_id)
            interrupted = True
        if not start_queued:
            self.pending_steers.clear()
            self.live_active = False
            queue = await self.queued()
            return {
                "state": "interrupted" if interrupted else "idle",
                "queued": len(queue),
            }
        steers = list(self.pending_steers.items())
        if steers:
            await self.rpc(
                "turn/start",
                threadId=self.ident,
                input=[{"type": "text", "text": value["text"]} for _, value in steers],
                clientUserMessageId=steers[0][0],
            )
            self.pending_steers.clear()
            self.live_active = True
            return {"state": "continued", "queued": len(steers)}
        queue = await self.queued()
        if queue:
            # Codex deliberately parks queued submissions after an explicit
            # turn/interrupt. Start the first one so the remaining native queue
            # can drain in order after it completes.
            params = {"threadId": self.ident}
            first = queue[0].get("id") if isinstance(queue[0], dict) else None
            if isinstance(first, str) and first:
                params["queuedSubmissionId"] = first
            await self.rpc("thread/queue/start", **params)
            self.live_active = True
            return {"state": "continued", "queued": len(queue)}
        if interrupted:
            self.live_active = False
            return {"state": "interrupted", "queued": 0}
        return {"state": "idle", "queued": 0}

    async def verify(self):
        info = (await self.rpc("thread/read", threadId=self.ident, includeTurns=False))["thread"]
        if info["id"] != self.ident or info.get("archived"):
            raise ValueError("thread unavailable")
        check_project(self.grant, info["cwd"])
        current = info.get("model") or info.get("modelId")
        if isinstance(current, dict):
            current = current.get("id") or current.get("model")
        self.current_model = current if isinstance(current, str) else None
        status = info["status"]
        kind = status["type"]
        if kind == "active":
            return "waiting" if status.get("activeFlags") else "running"
        return "failed" if kind == "systemError" else "idle"

    def event(self, message):
        params = message.get("params") or {}
        if params.get("threadId") != self.ident:
            return
        method = message["method"]
        if method == "turn/started":
            turn = params.get("turn") or {}
            self.live_active = True
            self.live_turn = turn.get("id") or params.get("turnId")
            self.pending_steers = {
                key: row for key, row in self.pending_steers.items()
                if row["turnId"] == self.live_turn
            }
            self.live_items.clear()
            self.live_order.clear()
            self.live_revision += 1
        elif method in {
            "item/started",
            "item/completed",
        }:
            item = params.get("item")
            if isinstance(item, dict):
                # A steer can add a user item inside the current turn. Start
                # a new live slice at that provider event so older temporary
                # frames cannot be appended after the new user input.
                if item.get("type") == "userMessage":
                    self.live_items.clear()
                    self.live_order.clear()
                # A watcher can attach after turn/started. Codex then sends
                # the currently active item without replaying that turn event.
                # Treat the item as live so development.read includes it.
                if method == "item/started":
                    self.live_active = True
                    turn_id = params.get("turnId")
                    if isinstance(turn_id, str) and turn_id:
                        self.live_turn = turn_id
                ident = item.get("id") or f"live-{len(self.live_order)}"
                if ident not in self.live_items:
                    self.live_order.append(ident)
                self.live_items[ident] = dict(item)
                self.live_revision += 1
        elif method in {
            "item/agentMessage/delta",
            "item/plan/delta",
            "item/reasoning/summaryTextDelta",
            "item/commandExecution/outputDelta",
        }:
            self.live_active = True
            turn_id = params.get("turnId")
            if isinstance(turn_id, str) and turn_id:
                self.live_turn = turn_id
            ident = params.get("itemId") or params.get("id") or f"live-{len(self.live_order)}"
            if ident not in self.live_items:
                kind = {
                    "item/agentMessage/delta": "agentMessage",
                    "item/plan/delta": "plan",
                    "item/reasoning/summaryTextDelta": "reasoning",
                    "item/commandExecution/outputDelta": "commandExecution",
                }[method]
                self.live_order.append(ident)
                self.live_items[ident] = {"id": ident, "type": kind}
            item = self.live_items[ident]
            delta = params.get("delta")
            if not isinstance(delta, str):
                delta = params.get("text") if isinstance(params.get("text"), str) else ""
            if method == "item/reasoning/summaryTextDelta":
                item["summaryText"] = (item.get("summaryText") or "") + delta
            elif method == "item/commandExecution/outputDelta":
                item["aggregatedOutput"] = (item.get("aggregatedOutput") or "") + delta
            else:
                item["text"] = (item.get("text") or "") + delta
            self.live_revision += 1
        elif method == "turn/completed":
            turn_id = (params.get("turn") or {}).get("id") or params.get("turnId")
            if not self.live_turn or not turn_id or turn_id == self.live_turn:
                self.live_active = False
                self.live_turn = None
                self.pending_steers.clear()
            self.live_revision += 1
            for key, prompt in list((self.pending or {}).items()):
                if getattr(prompt, "turn", None) == turn_id:
                    del self.pending[key]
        elif method == "thread/queue/changed":
            # Queue changes are emitted by the shared Codex daemon when the
            # IDE or Link adds/removes a durable follow-up. They are not turn
            # transcript items, but they must still wake the phone so it can
            # read the authoritative queue instead of waiting for fallback
            # polling.
            self.live_revision += 1
        if method == "serverRequest/resolved":
            if self.pending is not None:
                self.pending.pop(params["requestId"], None)
        elif "id" in message:
            try:
                prompt = codex_prompt(self, message)
            except (ValueError, KeyError, TypeError):
                return
            if prompt:
                prompt.turn = params.get("turnId")
                self.pending[message["id"]] = prompt

    def live_entries(self):
        result = []
        for ident in self.live_order:
            for role, text, *metadata in codex_display(self.live_items.get(ident, {})):
                values = dict(metadata[0]) if metadata and isinstance(metadata[0], dict) else {}
                values["live"] = True
                if isinstance(self.live_turn, str) and self.live_turn:
                    values["turnId"] = self.live_turn
                result.append((role, text, values))
        return result

    async def watch(self, items):
        async def subscribe():
            state = await self.verify()
            # The app-server may already have an active turn when Link
            # attaches. There may be no new turn/started event for this
            # watcher, so initialize the live view from the thread status.
            self.live_active = state in ("running", "waiting")
            self.pending = items
            info = (await self.rpc("thread/resume", threadId=self.ident, excludeTurns=True))[
                "thread"
            ]
            check_project(self.grant, info["cwd"])
            if info["id"] != self.ident:
                raise ValueError("unexpected session")
            self.ready.set()

        await asyncio.wait_for(subscribe(), 12)
        # Do not leave Requests with a dead client when the daemon closes its
        # socket. The reader is also the liveness signal for this long-lived
        # watcher. Requests will remove the client and establish a fresh one.
        await self._reader_done.wait()
        raise ConnectionError("Codex App Server connection closed")

    @property
    def closed(self):
        return self._reader_done.is_set()

    async def read(self, state):
        page = await self.rpc(
            "thread/turns/list",
            threadId=self.ident,
            limit=12,
            sortDirection="desc",
            itemsView="summary",
        )
        # Codex's summary view intentionally omits the in-progress turn's
        # assistant, reasoning and tool items.  That is efficient for an idle
        # transcript, but it makes a connected App show only the latest user
        # input while the CLI is working.  Expand just the newest active turn
        # so the normal 12-turn read stays bounded.
        turns = page.get("data") or []
        def turn_status(turn):
            status = turn.get("status") if isinstance(turn, dict) else None
            return status.get("type") if isinstance(status, dict) else status

        active = any(
            turn_status(turn) in {"inProgress", "active", "running", "waiting"}
            for turn in turns
            if isinstance(turn, dict)
        )
        if active and turns:
            full_page = await self.rpc(
                "thread/turns/list",
                threadId=self.ident,
                limit=1,
                sortDirection="desc",
                itemsView="full",
            )
            full_turns = full_page.get("data") or []
            if full_turns:
                full_turn = full_turns[0]
                full_id = full_turn.get("id") if isinstance(full_turn, dict) else None
                for index, turn in enumerate(turns):
                    if isinstance(turn, dict) and turn.get("id") == full_id:
                        turns[index] = full_turn
                        break
        entries = []
        for turn in reversed(turns):
            turn_id = turn.get("id") if isinstance(turn, dict) else None
            status = turn_status(turn)
            for item in turn.get("items", []):
                for role, text, *metadata in codex_display(item):
                    values = dict(metadata[0]) if metadata and isinstance(metadata[0], dict) else {}
                    if isinstance(turn_id, str) and turn_id:
                        values["turnId"] = turn_id
                    if isinstance(status, str) and status:
                        values["turnStatus"] = status
                    entries.append((role, text, values))
        if self.live_active:
            entries.extend(self.live_entries())
        if state in ("idle", "failed") and not active:
            self.pending_steers.clear()
        else:
            self._reconcile_steers(entries)
        if state == "idle" and turns and turns[0].get("status") == "failed":
            state = "failed"
        return state, entries

    async def send(self, state, text, key, check, model=None, effort=None):
        # Model and effort changes apply to a new turn only. A normal App
        # instruction should behave like pressing Enter in Codex's TUI.
        if model is not None:
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/#-]{0,191}", model):
                raise ValueError("invalid model")
            choices = {item["id"] for item in (await self.models())["models"]}
            if choices and model not in choices:
                raise ValueError("model unavailable")
        if effort is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}", effort):
            raise ValueError("invalid reasoning effort")
        if state in ("running", "waiting") and (model is not None or effort is not None):
            raise ValueError("wait for the current turn before changing model")
        params = {
            "threadId": self.ident, "input": [{"type": "text", "text": text}], "clientUserMessageId": key
        }
        if state in ("running", "waiting"):
            check()
            turn_id = await self._active_turn_id()
            if turn_id:
                await self.steer_native(text, key, turn_id)
                return "steered"
            # A watcher can briefly report an active state before it has a
            # turn id. Keep the input durable instead of dropping it.
            await self.queue_native(text, key)
            return "queued"
        info = (await self.rpc("thread/resume", threadId=self.ident, excludeTurns=True))["thread"]
        check_project(self.grant, info["cwd"])
        if info["id"] != self.ident:
            raise ValueError("unexpected session")
        check()
        if info["status"]["type"] == "active":
            await self.queue_native(text, key)
            return "queued"
        if model is not None:
            params["model"] = model
        if effort is not None:
            params["effort"] = effort
        await self.rpc("turn/start", **params)
        return "accepted"
