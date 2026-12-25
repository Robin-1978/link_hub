"""Local, user-selected native sessions. Never run the device's text as a shell command."""

import asyncio
import json
import logging
import os
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlencode

from websockets.asyncio.client import unix_connect
from websockets.exceptions import WebSocketException

from .project_requests import codex_prompt, opencode_prompt

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Entry:
    directory: str
    native: str | None
    title: str | None
    updated: int


def _short(value, limit=6000):
    text = value if isinstance(value, str) else str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _queued_text(item):
    """Extract only user text from a native pending input."""
    if not isinstance(item, dict):
        return None
    content = item.get("input")
    if content is None:
        payload = item.get("payload")
        content = payload.get("input") if isinstance(payload, dict) else None
        if content is None and isinstance(payload, dict) and isinstance(payload.get("text"), str):
            content = [{"type": "text", "text": payload["text"]}]
    if not isinstance(content, list):
        return None
    parts = [
        value.get("text", "")
        for value in content
        if isinstance(value, dict) and value.get("type") == "text"
    ]
    text = "\n".join(value for value in parts if isinstance(value, str)).strip()
    return _short(text) if text else None


def _queued_entries(items):
    result = []
    for item in items:
        text = _queued_text(item)
        if text:
            result.append(("user", "排队中\n" + text))
    return result


def codex_display(item):
    """Map persisted Codex items to safe, readable progress entries."""
    kind = item.get("type")
    if kind == "userMessage":
        text = "\n".join(
            p.get("text", "") for p in item.get("content", []) if p.get("type") == "text"
        )
        return [("user", _short(text))]
    if kind == "agentMessage":
        return [("assistant", _short(item.get("text", "")))]
    if kind == "reasoning":
        summary = "\n".join(item.get("summary") or [])
        if not summary:
            summary = item.get("summaryText") or ""
        return [("progress", "思考摘要\n" + _short(summary))] if summary else []
    if kind == "plan":
        return [("progress", "计划\n" + _short(item.get("text", "")))]
    if kind == "commandExecution":
        command = _short(item.get("command", ""), 240)
        output = _short(item.get("aggregatedOutput") or "")
        status = item.get("status")
        status = status.get("type", "") if isinstance(status, dict) else str(status or "")
        text = "运行命令\n$ " + command
        if output:
            text += "\n\n" + output
        if status and status not in ("completed", "exited"):
            text += "\n\n状态：" + status
        return [("tool", text)]
    if kind == "fileChange":
        changes = item.get("changes") or []
        if isinstance(changes, dict):
            changes = [dict(change, path=path) if isinstance(change, dict) else {"path": path}
                       for path, change in changes.items()]
        rendered = []
        for change in changes:
            if not isinstance(change, dict):
                continue
            path = change.get("path") or change.get("relativePath") or "文件变更"
            change_kind = change.get("kind")
            if isinstance(change_kind, dict):
                change_kind = change_kind.get("type") or change_kind.get("kind")
            title = str(path)
            if change_kind:
                title = f"{change_kind} · {title}"
            diff = change.get("diff") or change.get("patch") or change.get("unified_diff")
            if not diff and isinstance(change.get("content"), str):
                diff = change["content"]
            rendered.append(title + ("\n" + _short(str(diff), 6000) if diff else ""))
        return [("tool", "修改文件\n" + _short("\n\n".join(rendered) or "文件变更"))]
    if kind in {"mcpToolCall", "dynamicToolCall", "collabAgentToolCall"}:
        name = item.get("tool") or item.get("server") or kind
        status = item.get("status")
        if isinstance(status, dict):
            status = status.get("type") or status.get("status")
        text = "调用工具\n" + _short(str(name))
        if status:
            text += "\n状态：" + str(status)
        return [("tool", text)]
    if kind == "webSearch":
        return [("tool", "搜索\n" + _short(item.get("query", "")))]
    if kind == "subAgentActivity":
        return [("progress", "子 Agent 正在工作")]
    if kind == "sleep":
        return [("progress", "等待中")]
    if kind == "contextCompaction":
        return [("progress", "正在整理上下文")]
    return []


def check_project(grant, directory):
    if not directory or str(Path(directory).resolve(strict=True)) != grant["directory"]:
        raise ValueError("session moved")


async def cli(grant, *args):
    # Both CLIs authenticate locally. Do not inherit a remotely selected server.
    env = {
        k: v for k, v in os.environ.items() if k not in ("OPENCODE_SERVER_URL", "OPENCODE_SERVER")
    }
    if grant["provider"] == "codex":
        # A service launched outside the interactive IDE may not inherit the
        # Codex home override. Keep discovery and the app-server transport on
        # the same local account and state database.
        env.setdefault("CODEX_HOME", str(Path.home() / ".codex"))
    proc = await asyncio.create_subprocess_exec(
        grant["executable"],
        *args,
        cwd=grant["directory"],
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        payload = bytearray()
        while part := await proc.stdout.read(65536):
            payload.extend(part)
            if len(payload) > 8 * 1024 * 1024:
                raise ValueError("result too large")
        if await proc.wait():
            raise ValueError("native client unavailable")
        return json.loads(payload) if payload.strip() else None
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()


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
        except Exception as error:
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
            )
            self.ws = _StdioChannel(process)
            self._reader_done.clear()
            self._reader_task = asyncio.create_task(self._read_loop())
            try:
                await self.rpc(
                    "initialize",
                    clientInfo={"name": "link_node", "title": "Link", "version": "0.17.0"},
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
                clientInfo={"name": "link_node", "title": "Link", "version": "0.17.0"},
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
            value = value.get("effort") if isinstance(value, dict) else value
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
        result = await self.rpc("thread/queue/list", threadId=self.ident, limit=100)
        items = result.get("data", []) if isinstance(result, dict) else []
        return items if isinstance(items, list) else []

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

    async def interrupt(self):
        turn_id = await self._active_turn_id()
        interrupted = False
        if turn_id:
            await self.rpc("turn/interrupt", threadId=self.ident, turnId=turn_id)
            interrupted = True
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
            self.live_items.clear()
            self.live_order.clear()
            self.live_revision += 1
        elif method in {
            "item/started",
            "item/completed",
        }:
            item = params.get("item")
            if isinstance(item, dict):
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
            self.live_active = False
            self.live_revision += 1
            for key, prompt in list((self.pending or {}).items()):
                turn = params.get("turn") or {}
                if getattr(prompt, "turn", None) == turn.get("id"):
                    del self.pending[key]
            turn_id = (params.get("turn") or {}).get("id") or params.get("turnId")
            if turn_id == self.live_turn:
                self.live_turn = None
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
            result.extend(codex_display(self.live_items.get(ident, {})))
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
        entries = []
        for turn in reversed(page["data"]):
            for item in turn.get("items", []):
                entries.extend(codex_display(item))
        if self.live_active:
            entries.extend(self.live_entries())
        if state == "idle" and page["data"] and page["data"][0].get("status") == "failed":
            state = "failed"
        return state, entries

    async def send(self, state, text, key, check, model=None, effort=None):
        # Never steer a turn already in progress. Keep the IDE's own approval policy.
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
        params = dict(
            threadId=self.ident, input=[{"type": "text", "text": text}], clientUserMessageId=key
        )
        if state in ("running", "waiting"):
            check()
            await self.rpc("thread/queue/add", **params)
            return "queued"
        info = (await self.rpc("thread/resume", threadId=self.ident, excludeTurns=True))["thread"]
        check_project(self.grant, info["cwd"])
        if info["id"] != self.ident:
            raise ValueError("unexpected session")
        check()
        if info["status"]["type"] == "active":
            await self.rpc("thread/queue/add", **params)
            return "queued"
        if model is not None:
            params["model"] = model
        if effort is not None:
            params["effort"] = effort
        await self.rpc("turn/start", **params)
        return "accepted"


class OpenCode:
    """OpenCode v2 native API, using the installed CLI's local service client."""

    def __init__(self, grant):
        self.grant = grant
        self.ident = grant["native"]
        if self.ident is not None and not re.fullmatch(r"ses_[A-Za-z0-9_-]+", self.ident):
            raise ValueError("invalid OpenCode session")
        self.path = "/api/session/" + self.ident if self.ident else None
        self.ready = asyncio.Event()
        self.current_model = None
        self._models = None

    @asynccontextmanager
    async def connect(self):
        yield self

    async def get(self, path):
        return (await cli(self.grant, "api", "GET", path))["data"]

    async def post(self, path, data):
        return await cli(
            self.grant, "api", "POST", path, "--data", json.dumps(data, ensure_ascii=False)
        )

    async def patch(self, path, data):
        return await cli(
            self.grant, "api", "PATCH", path, "--data", json.dumps(data, ensure_ascii=False)
        )

    async def entries(self):
        for project in await cli(self.grant, "api", "GET", "/api/project"):
            if project.get("canonical"):
                yield Entry(
                    project["canonical"],
                    None,
                    None,
                    (project.get("time", {}).get("updated") or 0) // 1000,
                )
        query = {"limit": 100, "order": "desc", "parentID": "null", "archived": "false"}
        while True:
            page = await cli(self.grant, "api", "GET", "/api/session?" + urlencode(query))
            for item in page["data"]:
                if item.get("parentID") or item["time"].get("archived"):
                    continue
                yield Entry(
                    item["location"]["directory"],
                    item["id"],
                    item.get("title"),
                    item["time"]["updated"] // 1000,
                )
            after = (page.get("cursor") or {}).get("next")
            if not page["data"] or not after or after == query.get("cursor"):
                break
            query = {"cursor": after, "limit": 100}

    async def start(self, text, key, check):
        check()
        data = await self.post("/api/session", {"location": {"directory": self.grant["directory"]}})
        native = data["data"]["id"]
        session = OpenCode(dict(self.grant, native=native))
        await session.verify_project()
        await session.send("idle", text, key, check)
        return native

    async def watch(self, items):
        async def poll():
            await self.verify_project()
            current = {}
            for kind in ("permission", "form"):
                for item in await self.get(self.path + "/" + kind):
                    # Keep the same phone token only for the exact same native request.
                    key = (kind, json.dumps(item, sort_keys=True))
                    try:
                        prompt = items.get(key) or opencode_prompt(self, kind, item)
                    except (KeyError, ValueError, TypeError):
                        continue
                    if prompt:
                        current[key] = prompt
            items.clear()
            items.update(current)
            self.ready.set()

        while True:
            await asyncio.wait_for(poll(), 12)
            await asyncio.sleep(6)

    async def verify(self):
        await self.verify_project()
        active = await self.get("/api/session/active")
        return "running" if self.ident in active else "idle"

    async def queued(self):
        items = await self.get(self.path + "/inbox")
        if isinstance(items, dict):
            items = items.get("data", [])
        return [
            item
            for item in (items if isinstance(items, list) else [])
            if isinstance(item, dict)
            and item.get("type") == "user"
            and item.get("delivery") == "queue"
        ]

    @staticmethod
    def queued_entries(items):
        return _queued_entries(items)

    async def interrupt(self):
        response = await self.post(self.path + "/interrupt?resume=true", {})
        data = response.get("data", response) if isinstance(response, dict) else {}
        interrupted = bool(data.get("interrupted")) if isinstance(data, dict) else False
        queue = await self.queued()
        if queue:
            # OpenCode intentionally keeps queue-delivery inbox items parked
            # after an explicit interrupt. Promote only the first item to
            # steer, preserving order while waking the session. The remaining
            # queue stays native and drains one item at a time.
            first = queue[0]
            ident = first.get("id")
            if isinstance(ident, str) and ident:
                await self.patch(self.path + "/inbox/" + quote(ident, safe=""), {"delivery": "steer"})
            return {"state": "continued", "queued": len(queue)}
        return {"state": "interrupted" if interrupted else "idle", "queued": 0}

    async def verify_project(self):
        info = await self.get(self.path)
        if info["id"] != self.ident or info.get("time", {}).get("archived") or info.get("parentID"):
            raise ValueError("session unavailable")
        check_project(self.grant, info["location"]["directory"])
        current = info.get("model") or info.get("modelID")
        if isinstance(current, dict):
            provider = current.get("providerID")
            ident = current.get("id") or current.get("modelID")
            variant = current.get("variant")
            current = f"{provider}/{ident}" if provider and ident else None
            if current and variant:
                current += "#" + str(variant)
        self.current_model = current if isinstance(current, str) else None

    async def models(self):
        if self._models is not None:
            return {
                "models": self._models,
                **({"current": self.current_model} if self.current_model else {}),
            }
        payload = await self.get("/api/model")
        if isinstance(payload, dict) and isinstance(payload.get("data"), list):
            payload = payload["data"]
        models = []
        if isinstance(payload, list) and all(
            isinstance(item, dict) and item.get("providerID") for item in payload
        ):
            for item in payload:
                provider_id = item["providerID"]
                ident = item.get("modelID") or item.get("id")
                if not isinstance(ident, str):
                    continue
                variants = item.get("variants") or []
                if isinstance(variants, dict):
                    variants = list(variants)
                variants = [str(v.get("id") if isinstance(v, dict) else v) for v in variants]
                result = {
                    "id": f"{provider_id}/{ident}",
                    "title": str(item.get("name") or ident)[:120],
                    "provider": str(provider_id),
                }
                if variants:
                    result["efforts"] = variants[:16]
                models.append(result)
            self._models = models[:200]
            return {
                "models": self._models,
                **({"current": self.current_model} if self.current_model else {}),
            }
        if isinstance(payload, dict):
            providers = payload.get("all") or payload.get("providers") or payload
        else:
            providers = payload or []
        if isinstance(providers, list):
            providers = {p.get("id"): p for p in providers if isinstance(p, dict) and p.get("id")}
        if isinstance(providers, dict):
            for provider_id, provider in providers.items():
                if not isinstance(provider, dict):
                    continue
                catalog = provider.get("models") or provider.get("data") or {}
                if isinstance(catalog, list):
                    catalog = {
                        item.get("id") or item.get("modelID"): item
                        for item in catalog
                        if isinstance(item, dict)
                    }
                if not isinstance(catalog, dict):
                    continue
                for model_id, item in catalog.items():
                    if not isinstance(model_id, str) or not isinstance(item, dict):
                        continue
                    ident = item.get("id") or model_id
                    if not isinstance(ident, str):
                        continue
                    selector = f"{provider_id}/{ident}"
                    variants = item.get("variants") or []
                    if isinstance(variants, dict):
                        variants = list(variants)
                    variants = [str(v.get("id") if isinstance(v, dict) else v) for v in variants]
                    result = {
                        "id": selector,
                        "title": str(item.get("name") or ident)[:120],
                        "provider": str(provider_id),
                    }
                    if variants:
                        result["efforts"] = variants[:16]
                    models.append(result)
        self._models = models[:200]
        return {
            "models": self._models,
            **({"current": self.current_model} if self.current_model else {}),
        }

    async def read(self, state):
        items = await self.get(self.path + "/message?limit=24&order=desc")
        entries = []
        for item in reversed(items):
            if item["type"] == "user":
                entries.append(("user", item["text"]))
            elif item["type"] == "assistant":
                for part in item.get("content", []):
                    if part["type"] == "text":
                        entries.append(("assistant", _short(part.get("text", ""))))
                    elif part["type"] == "reasoning":
                        entries.append(
                            ("progress", "思考摘要\n" + _short(part.get("text", "") or "正在分析"))
                        )
                    elif part["type"] == "tool":
                        state_info = part.get("state") or {}
                        status = state_info.get("status", "")
                        text = "调用工具\n" + _short(part.get("name", "工具"))
                        if status:
                            text += "\n状态：" + str(status)
                        if status == "completed":
                            output = state_info.get("content") or []
                            values = [
                                p.get("text", "")
                                for p in output
                                if isinstance(p, dict) and p.get("type") == "text"
                            ]
                            if values:
                                text += "\n\n" + _short("\n".join(values))
                        entries.append(("tool", text))
                if item.get("error"):
                    state = "failed"
            elif item["type"] == "shell":
                text = "运行命令\n$ " + _short(item.get("command", ""), 240)
                output = item.get("output") or {}
                if output.get("output"):
                    text += "\n\n" + _short(output["output"])
                if item.get("status") and item["status"] not in ("exited",):
                    text += "\n状态：" + item["status"]
                entries.append(("tool", text))
            elif item["type"] == "compaction":
                entries.append(("progress", "正在整理上下文\n" + _short(item.get("summary", ""))))
            elif item["type"] in {"system", "synthetic", "skill"} and item.get("text"):
                entries.append(("progress", _short(item["text"])))
        if state == "running" and await self.get(self.path + "/permission"):
            state = "waiting"
        return state, entries

    async def send(self, state, text, key, check, model=None, effort=None):
        check()
        if model is not None:
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/#-]{0,191}", model):
                raise ValueError("invalid model")
            provider, selected = model.split("/", 1)
            variant = effort
            if "#" in selected:
                selected, variant = selected.split("#", 1)
            choices = {item["id"] for item in (await self.models())["models"]}
            if choices and f"{provider}/{selected}" not in choices:
                raise ValueError("model unavailable")
            data = {"model": {"providerID": provider, "id": selected}}
            if variant:
                data["model"]["variant"] = variant
            await self.post(self.path + "/model", data)
        response = await self.post(
            self.path + "/prompt", {"text": text, "id": "msg_" + key, "delivery": "queue"}
        )
        if response["data"]["sessionID"] != self.ident:
            raise ValueError("unexpected session")
        return "queued" if state in ("running", "waiting") else "accepted"


PROVIDERS = {"codex": Codex, "opencode": OpenCode}
