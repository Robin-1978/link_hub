"""OpenCode v2 local API adapter."""

import asyncio
import json
import re
from contextlib import asynccontextmanager
from urllib.parse import quote, urlencode

from .project_adapters import Entry, _queued_entries, _short, check_project, cli
from .project_requests import opencode_prompt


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
                metadata = {"origin": "native"}
                ident = item.get("id")
                if isinstance(ident, str) and ident.startswith("msg_"):
                    request = ident[4:]
                    if request:
                        metadata["clientRequestId"] = request
                entries.append(("user", item["text"], metadata))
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
