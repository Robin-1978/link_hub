"""Local, user-selected native sessions. Never run the device's text as a shell command."""

import asyncio
import json
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path

from websockets.asyncio.client import unix_connect

from .project_requests import codex_prompt, opencode_prompt


def check_project(grant, directory):
    if not directory or str(Path(directory).resolve(strict=True)) != grant["directory"]:
        raise ValueError("session moved")


async def cli(grant, *args):
    # Both CLIs authenticate locally. Do not inherit a remotely selected server.
    env = {
        k: v for k, v in os.environ.items() if k not in ("OPENCODE_SERVER_URL", "OPENCODE_SERVER")
    }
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


class Codex:
    def __init__(self, grant):
        self.grant = grant
        self.ident = grant["native"]
        self.serial = 0
        self.pending = None

    async def rpc(self, method, **params):
        self.serial += 1
        await self.ws.send(json.dumps({"id": self.serial, "method": method, "params": params}))
        while True:
            data = json.loads(await self.ws.recv())
            if "method" in data or data.get("id") != self.serial:
                if self.pending is not None:
                    self.event(data)
                continue
            if "error" in data:
                raise ValueError("Codex rejected the request")
            return data["result"]

    @asynccontextmanager
    async def connect(self):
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
            await self.rpc(
                "initialize",
                clientInfo={"name": "link_node", "title": "Link", "version": "0.13.0"},
                capabilities={"experimentalApi": True},
            )
            await self.ws.send(json.dumps({"method": "initialized"}))
            yield self

    async def verify(self):
        info = (await self.rpc("thread/read", threadId=self.ident, includeTurns=False))["thread"]
        if info["id"] != self.ident or info.get("archived"):
            raise ValueError("thread unavailable")
        check_project(self.grant, info["cwd"])
        status = info["status"]
        kind = status["type"]
        if kind == "active":
            return "waiting" if status.get("activeFlags") else "running"
        return "failed" if kind == "systemError" else "idle"

    def event(self, message):
        params = message.get("params") or {}
        if params.get("threadId") != self.ident:
            return
        if message["method"] == "serverRequest/resolved":
            self.pending.pop(params["requestId"], None)
        elif message["method"] == "turn/completed":
            for key, prompt in list(self.pending.items()):
                if prompt.turn == params["turn"]["id"]:
                    del self.pending[key]
        elif "id" in message:
            try:
                prompt = codex_prompt(self, message)
            except (ValueError, KeyError, TypeError):
                return
            if prompt:
                prompt.turn = params.get("turnId")
                self.pending[message["id"]] = prompt

    async def watch(self, items):
        async def subscribe():
            await self.verify()
            self.pending = items
            info = (await self.rpc("thread/resume", threadId=self.ident, excludeTurns=True))[
                "thread"
            ]
            check_project(self.grant, info["cwd"])
            if info["id"] != self.ident:
                raise ValueError("unexpected session")

        await asyncio.wait_for(subscribe(), 12)
        async for raw in self.ws:
            self.event(json.loads(raw))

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
            if (turn.get("startedAt") or 0) * 1000 < self.grant["since"]:
                continue
            for item in turn.get("items", []):
                if item["type"] == "userMessage":
                    text = "\n".join(p["text"] for p in item["content"] if p["type"] == "text")
                    entries.append(("user", text))
                elif item["type"] == "agentMessage":
                    entries.append(("assistant", item["text"]))
        if state == "idle" and page["data"] and page["data"][0].get("status") == "failed":
            state = "failed"
        return state, entries

    async def send(self, state, text, key, check):
        # Never steer a turn already in progress. Keep the IDE's own approval policy.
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
        await self.rpc("turn/start", **params)
        return "accepted"


class OpenCode:
    """OpenCode v2 native API, using the installed CLI's local service client."""

    def __init__(self, grant):
        self.grant = grant
        self.ident = grant["native"]
        if not re.fullmatch(r"ses_[A-Za-z0-9_-]+", self.ident):
            raise ValueError("invalid OpenCode session")
        self.path = "/api/session/" + self.ident

    @asynccontextmanager
    async def connect(self):
        yield self

    async def get(self, path):
        return (await cli(self.grant, "api", "GET", path))["data"]

    async def post(self, path, data):
        return await cli(
            self.grant, "api", "POST", path, "--data", json.dumps(data, ensure_ascii=False)
        )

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

        while True:
            await asyncio.wait_for(poll(), 12)
            await asyncio.sleep(6)

    async def verify(self):
        await self.verify_project()
        active = await self.get("/api/session/active")
        return "running" if self.ident in active else "idle"

    async def verify_project(self):
        info = await self.get(self.path)
        if info["id"] != self.ident or info.get("time", {}).get("archived") or info.get("parentID"):
            raise ValueError("session unavailable")
        check_project(self.grant, info["location"]["directory"])

    async def read(self, state):
        items = await self.get(self.path + "/message?limit=24&order=desc")
        entries = []
        for item in reversed(items):
            if item["time"]["created"] < self.grant["since"]:
                continue
            if item["type"] == "user":
                entries.append(("user", item["text"]))
            elif item["type"] == "assistant":
                entries.append(
                    (
                        "assistant",
                        "\n".join(p["text"] for p in item["content"] if p["type"] == "text"),
                    )
                )
                if item.get("error"):
                    state = "failed"
        if state == "running" and await self.get(self.path + "/permission"):
            state = "waiting"
        return state, entries

    async def send(self, state, text, key, check):
        check()
        response = await self.post(
            self.path + "/prompt", {"text": text, "id": "msg_" + key, "delivery": "queue"}
        )
        if response["data"]["sessionID"] != self.ident:
            raise ValueError("unexpected session")
        return "queued" if state in ("running", "waiting") else "accepted"


PROVIDERS = {"codex": Codex, "opencode": OpenCode}
