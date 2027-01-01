"""OpenCode v2 local API adapter."""

import asyncio
import json
import re
from contextlib import asynccontextmanager
from time import monotonic
from urllib.parse import quote, urlencode

from .opencode_service import OpenCodeService, OpenCodeServiceUnavailable, discover_service
from .project_common import (
    Entry,
    _queued_entries,
    _queued_text,
    _request_id,
    _short,
    check_project,
    cli,
    stable_entry_id,
)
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
        self._service = None
        self._service_retry_at = 0.0
        self.live_active = None
        self.live_revision = 0

    @asynccontextmanager
    async def connect(self):
        try:
            yield self
        finally:
            await self._close_service()

    async def _close_service(self):
        service, self._service = self._service, None
        if service is not None:
            await service.close()

    async def _service_call(self, method, path, data=None):
        now = monotonic()
        if self._service is None and now >= self._service_retry_at:
            endpoint = discover_service()
            if endpoint is not None:
                self._service = OpenCodeService(endpoint)
            else:
                # Avoid reading and parsing the discovery file for every
                # endpoint in a fallback-only request.
                self._service_retry_at = now + 2
        if self._service is not None:
            try:
                return await self._service.request(method, path, data)
            except OpenCodeServiceUnavailable:
                await self._close_service()
                self._service_retry_at = monotonic() + 3
        args = ["api", method, path]
        if data is not None:
            args += ["--data", json.dumps(data, ensure_ascii=False)]
        return await cli(self.grant, *args)

    async def get(self, path):
        return (await self._service_call("GET", path))["data"]

    async def post(self, path, data):
        return await self._service_call("POST", path, data)

    async def patch(self, path, data):
        return await self._service_call("PATCH", path, data)

    async def entries(self):
        for project in await self._service_call("GET", "/api/project"):
            if project.get("canonical"):
                yield Entry(
                    project["canonical"],
                    None,
                    None,
                    (project.get("time", {}).get("updated") or 0) // 1000,
                )
        query = {"limit": 100, "order": "desc", "parentID": "null", "archived": "false"}
        while True:
            page = await self._service_call("GET", "/api/session?" + urlencode(query))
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
        async with session.connect():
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
            # Optional status must neither launch a CLI nor hide an approval.
            if self._service:
                try:
                    active = await self._service.request("GET", "/api/session/active")
                    self.live_active = self.ident in active["data"]
                except (OSError, ValueError, KeyError, TypeError):
                    self.live_active = None
            else:
                self.live_active = None

        while True:
            await asyncio.wait_for(poll(), 12)
            await asyncio.sleep(6)

    async def verify(self):
        await self.verify_project()
        active = await self.get("/api/session/active")
        self.live_active = self.ident in active
        return "running" if self.live_active else "idle"

    async def pending_inputs(self):
        # One provider snapshot. Control items and internal messages are not
        # user input, even when they also have a delivery mode.
        items = await self.get(self.path + "/inbox")
        if isinstance(items, dict):
            items = items.get("data")
        queued, steers = [], []
        for item in items if isinstance(items, list) else ():
            if not isinstance(item, dict) or item.get("type") != "user":
                continue
            if item.get("delivery") == "queue":
                queued.append(item)
            elif item.get("delivery") == "steer":
                steers.append({"text": _queued_text(item), "clientRequestId": _request_id(item)})
        return queued, steers

    @staticmethod
    def queued_entries(items):
        return _queued_entries(items)

    async def interrupt(self, start_queued=False):
        if start_queued:
            queue, _ = await self.pending_inputs()
            if not queue:
                return {"state": "idle", "queued": 0}
            ident = queue[0].get("id")
            if not isinstance(ident, str) or not ident:
                return {"state": "unknown", "queued": len(queue)}
        resume = "true" if start_queued else "false"
        response = await self.post(self.path + "/interrupt?resume=" + resume, {})
        data = response.get("data", response) if isinstance(response, dict) else {}
        interrupted = bool(data.get("interrupted")) if isinstance(data, dict) else False
        if start_queued:
            # OpenCode intentionally keeps queue-delivery inbox items parked
            # after an explicit interrupt. Promote only the first item to
            # steer, preserving order while waking the session. The remaining
            # queue stays native and drains one item at a time.
            await self.patch(self.path + "/inbox/" + quote(ident, safe=""), {"delivery": "steer"})
            return {"state": "continued", "queued": len(queue)}
        return {"state": "interrupted" if interrupted else "idle", "queued": 0}

    async def verify_project(self):
        info = await self.get(self.path)
        if info["id"] != self.ident or info.get("time", {}).get("archived") or info.get("parentID"):
            raise ValueError("session unavailable")
        check_project(self.grant, info["location"]["directory"])
        # Reuse the session timestamp already fetched by the watcher. A new
        # message can replace a pending steer while the session stays active.
        updated = (info.get("time") or {}).get("updated")
        if isinstance(updated, int):
            self.live_revision = updated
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
        models_by_id = {}
        order = []

        def variants(item):
            values = (
                item.get("variants")
                or item.get("reasoningEfforts")
                or item.get("efforts")
                or []
            )
            if isinstance(values, dict):
                values = [
                    value.get("id") if isinstance(value, dict) and value.get("id") else key
                    for key, value in values.items()
                ]
            elif not isinstance(values, list):
                values = [values]
            result = []
            for value in values:
                if isinstance(value, dict):
                    value = value.get("id") or value.get("name")
                if isinstance(value, str) and re.fullmatch(
                    r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}", value
                ) and value not in result:
                    result.append(value)
            return result

        def add(item, provider_hint=None, model_hint=None):
            if not isinstance(item, dict):
                return
            provider = item.get("providerID") or item.get("provider") or provider_hint
            ident = item.get("modelID") or item.get("id") or model_hint
            if isinstance(provider, dict):
                provider = provider.get("id") or provider.get("name")
            if not isinstance(provider, str) and isinstance(ident, str) and "/" in ident:
                provider, ident = ident.split("/", 1)
            elif isinstance(provider, str) and isinstance(ident, str) and ident.startswith(
                provider + "/"
            ):
                ident = ident[len(provider) + 1 :]
            if not isinstance(provider, str) or not isinstance(ident, str):
                return
            selector = f"{provider}/{ident}"
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/#-]{0,191}", selector):
                return
            effort_values = variants(item)
            default = item.get("defaultVariant") or item.get("defaultReasoningEffort")
            experimental = item.get("experimental")
            if not default and isinstance(experimental, dict):
                default = experimental.get("defaultVariant")
            result = models_by_id.get(selector)
            if result is None:
                result = {
                    "id": selector,
                    "title": str(item.get("name") or item.get("displayName") or ident)[:120],
                    "provider": provider,
                }
                models_by_id[selector] = result
                order.append(selector)
            if effort_values:
                merged = list(result.get("efforts", []))
                for value in effort_values:
                    if value not in merged:
                        merged.append(value)
                result["efforts"] = merged
            if isinstance(default, str) and default in result.get("efforts", []):
                result["defaultEffort"] = default

        def visit(value, provider_hint=None, model_hint=None):
            if isinstance(value, list):
                for item in value:
                    visit(item, provider_hint)
                return
            if not isinstance(value, dict):
                return
            if value.get("providerID"):
                add(value, provider_hint, model_hint)
                return
            if "data" in value:
                visit(value["data"], provider_hint)
                return
            if "all" in value:
                visit(value["all"])
                return
            if "providers" in value:
                visit(value["providers"])
                return
            if "models" in value:
                provider = value.get("providerID") or value.get("id") or provider_hint
                catalog = value["models"]
                if isinstance(catalog, list):
                    visit(catalog, provider)
                elif isinstance(catalog, dict):
                    for ident, item in catalog.items():
                        visit(item, provider, ident)
                return
            if provider_hint is not None and model_hint is not None:
                add(value, provider_hint, model_hint)
                return
            for provider, item in value.items():
                if isinstance(item, dict):
                    visit(item, provider)

        visit(payload)
        self._models = [models_by_id[ident] for ident in order]
        return {
            "models": self._models,
            **({"current": self.current_model} if self.current_model else {}),
        }

    async def read(self, state):
        items = await self.get(self.path + "/message?limit=24&order=desc")
        entries = []
        for item in reversed(items):
            def metadata(suffix=None, *, item=item, **extra):
                values = {"entryId": stable_entry_id(item, "opencode", suffix)}
                values.update({key: value for key, value in extra.items() if value is not None})
                return values

            if item["type"] == "user":
                values = metadata(origin="native")
                ident = item.get("id")
                if isinstance(ident, str) and ident.startswith("msg_"):
                    request = ident[4:]
                    if request:
                        values["clientRequestId"] = request
                entries.append(("user", item["text"], values))
            elif item["type"] == "assistant":
                # OpenCode v2 marks a completed answer with a terminal finish
                # reason; tool-call steps are intermediate commentary.
                finish = item.get("finish")
                phase = None
                if isinstance(finish, str) and finish:
                    phase = "commentary" if finish == "tool-calls" else "final"
                for part_index, part in enumerate(item.get("content", [])):
                    if part["type"] == "text":
                        entries.append(
                            (
                                "assistant",
                                _short(part.get("text", "")),
                                metadata(part_index, phase=part.get("phase") or phase),
                            )
                        )
                    elif part["type"] == "reasoning":
                        entries.append(
                            (
                                "progress",
                                "思考摘要\n" + _short(part.get("text", "") or "正在分析"),
                                metadata(f"reasoning-{part_index}"),
                            )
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
                        entries.append(("tool", text, metadata(f"tool-{part_index}")))
                if item.get("error"):
                    state = "failed"
            elif item["type"] == "shell":
                text = "运行命令\n$ " + _short(item.get("command", ""), 240)
                output = item.get("output") or {}
                if output.get("output"):
                    text += "\n\n" + _short(output["output"])
                if item.get("status") and item["status"] not in ("exited",):
                    text += "\n状态：" + item["status"]
                entries.append(("tool", text, metadata("shell")))
            elif item["type"] == "compaction":
                entries.append(
                    ("progress", "正在整理上下文\n" + _short(item.get("summary", "")), metadata("compaction"))
                )
            elif item["type"] in {"system", "synthetic", "skill"} and item.get("text"):
                entries.append(("progress", _short(item["text"]), metadata(item["type"])))
        if state == "running" and await self.get(self.path + "/permission"):
            state = "waiting"
        return state, entries

    async def send(self, state, text, key, check, model=None, effort=None):
        check()
        if effort is not None and not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}", effort
        ):
            raise ValueError("invalid reasoning effort")
        selected_model = model
        if selected_model is None and effort is not None:
            selected_model = self.current_model
        if selected_model is not None:
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/#-]{0,191}", selected_model):
                raise ValueError("invalid model")
            if "/" not in selected_model:
                raise ValueError("invalid model")
            provider, selected = selected_model.split("/", 1)
            variant = effort
            if "#" in selected:
                selected, current_variant = selected.split("#", 1)
                if variant is None:
                    variant = current_variant
            choices = {item["id"] for item in (await self.models())["models"]}
            if choices and f"{provider}/{selected}" not in choices:
                raise ValueError("model unavailable")
            data = {"model": {"providerID": provider, "id": selected}}
            if variant:
                data["model"]["variant"] = variant
            await self.post(self.path + "/model", data)
        response = await self.post(
            self.path + "/prompt",
            {
                "text": text,
                "id": "msg_" + key,
                # OpenCode v2 follows the same distinction as Codex. A normal
                # prompt while active is a steer at the next step boundary.
                # Explicit queue delivery waits until the session is idle.
                "delivery": "steer" if state in ("running", "waiting") else "queue",
            },
        )
        if response["data"]["sessionID"] != self.ident:
            raise ValueError("unexpected session")
        return "steered" if state in ("running", "waiting") else "accepted"
