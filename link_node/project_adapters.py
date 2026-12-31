"""Provider-backed projections for local, user-selected sessions."""

import asyncio
import json
import logging
import re
import time
import uuid
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from .adapters import ACPConnection, adapter_command
from .processes import runner_process
from .project_common import (
    Entry,
    _queued_entries,
    _short,
    check_project,
    cli,
    codex_display,
    queued_details,
    queued_summaries,
)
from .project_requests import Prompt

# Keep the shared projection helpers importable from this module for the
# existing test and catalog surface while their implementation lives in the
# dependency-free common module.
__all__ = [
    "ACPProject",
    "Entry",
    "_queued_entries",
    "_short",
    "check_project",
    "cli",
    "codex_display",
    "queued_details",
    "queued_summaries",
]


def _choices(options, category):
    """Only expose values the device protocol can send back, including grouped options."""
    pattern = (
        r"[a-zA-Z0-9][a-zA-Z0-9._:/#-]{0,191}"
        if category == "model"
        else r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}"
    )
    for option in options:
        if option.get("type") != "select" or option.get("category") != category:
            continue
        choices = {}
        for group in option.get("options", []):
            for item in group.get("options", [group]):
                value = item.get("value")
                if isinstance(value, str) and re.fullmatch(pattern, value):
                    choices[value] = _short(item.get("name") or value, 80)
        return option, choices
    return {}, {}


def _models(options):
    model, models = _choices(options, "model")
    effort, efforts = _choices(options, "thought_level")
    return {
        "models": [{"id": key, "title": title} for key, title in list(models.items())[:160]],
        **({"current": model["currentValue"]} if model.get("currentValue") in models else {}),
        "efforts": list(efforts)[:32],
        **(
            {"currentEffort": effort["currentValue"]}
            if effort.get("currentValue") in efforts
            else {}
        ),
    }


class ACPProject:
    """One process per ACP turn. Persist inputs, final text and the last model choices."""

    def __init__(self, grant):
        self.grant = grant
        self.requests = grant.get("_requests")
        self.stack = AsyncExitStack()
        self.live_active = False
        self.live_revision = 0
        self.live = []
        self.decision = None
        self.records = []
        self.choices = {}

    @asynccontextmanager
    async def connect(self):
        try:
            yield self
        finally:
            if not self.live_active:
                await self.stack.aclose()

    async def entries(self):
        db = self.grant.get("_db")
        source = self.grant.get("id")
        seen = False
        if db is not None and source:
            rows = db.execute(
                "SELECT directory,native,title,touched FROM development_grants "
                "WHERE source=? ORDER BY touched DESC",
                (source,),
            ).fetchall()
            for row in rows:
                seen = True
                yield Entry(row["directory"], row["native"], row["title"], row["touched"])
        workspace = self.grant.get("workspace")
        if not seen and workspace:
            path = Path(workspace)
            if path.is_dir():
                yield Entry(str(path), None, path.name or "工作区", 0)

    async def verify(self):
        check_project(self.grant, self.grant["directory"])
        if self.live_active:
            return "running"
        # The preceding write may have finished while this request waited for the share.
        self.records = json.loads(self.grant.get("messages") or "[]")
        self.choices = json.loads(self.grant.get("models") or "{}")
        if self.records and self.records[-1].get("turnStatus") in ("running", "failed"):
            return "failed"  # A process restart cannot confirm external side effects.
        return "idle"

    def _command(self):
        return adapter_command(self.grant["provider"], self.grant["executable"])

    @staticmethod
    def local_only(native):
        return bool(native and re.fullmatch(r"link-[a-f0-9]{32}", native))

    async def _open(self, check, model=None, effort=None):
        check()
        path = self.grant["directory"]
        proc = await self.stack.enter_async_context(runner_process(self._command(), path))
        client = self.client = ACPConnection(proc)
        await client.initialize()
        native = self.grant.get("native")
        await client.open(path, [], None if self.local_only(native) else native)
        for category, value in (("model", model), ("thought_level", effort)):
            if value is None:
                continue
            option, choices = _choices(client.options, category)
            if value not in choices:
                return False
            if value != option.get("currentValue"):
                check()
                result = await client.rpc(
                    "session/set_config_option",
                    {
                        "sessionId": client.ident,
                        "configId": option["id"],
                        "value": value,
                    },
                )
                client.options = result["configOptions"]
                if _choices(client.options, category)[0].get("currentValue") != value:
                    return False
        check()
        self.choices = _models(client.options)
        return True

    async def start(self, text, key, check):
        await asyncio.wait_for(self._open(check), 30)
        self.initial = text, key, check
        return self.client.ident if self.client.restore else f"link-{uuid.uuid4().hex}"

    async def persist_initial(self, share):
        self.grant["id"] = share
        self._submit(*self.initial)

    def _save(self):
        db = self.grant["_db"]
        self.records = self.records[-120:]
        with db:
            db.execute(
                "UPDATE development_sessions SET messages=?,models=?,touched=? WHERE id=?",
                (
                    json.dumps(self.records, ensure_ascii=False),
                    json.dumps(self.choices, ensure_ascii=False),
                    time.time_ns(),
                    self.grant["id"],
                ),
            )

    def _submit(self, text, key, check):
        check()
        share = self.grant["id"]
        self.records.append(
            {
                "role": "user",
                "text": _short(text, 8192),
                "origin": "app",
                "entryId": "acp-input:" + key,
                "clientRequestId": key,
                "turnStatus": "running",
            }
        )
        self._save()
        self.live_active = True
        self.requests.start_turn(share, self, self._run(text, key, check))

    async def _run(self, text, key, check):
        message = self.records[-1]
        try:
            check()
            reason, answer = await self.client.prompt(text, self._permission, self._update)
            check()
            if reason == "end_turn":
                message["turnStatus"] = "completed"
                if answer.strip():
                    self.records.append(
                        {
                            "role": "assistant",
                            "text": answer,
                            "phase": "final",
                            "entryId": "acp-answer:" + key,
                        }
                    )
            elif reason == "cancelled":
                message["turnStatus"] = "interrupted"
            else:
                message["turnStatus"] = "failed"
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            logging.getLogger(__name__).warning("ACP project turn failed (%s)", type(exc).__name__)
            message["turnStatus"] = "failed"
        finally:
            if message["turnStatus"] == "running":
                message["turnStatus"] = "failed"
            try:
                self._save()
            finally:
                await self.stack.aclose()
                self.live_active = False
                self.live.clear()
        return message["turnStatus"]

    def _update(self, update):
        kind = update["sessionUpdate"]
        if kind == "agent_message_chunk" and update["content"]["type"] == "text":
            text = update["content"]["text"]
            if self.live and self.live[-1][0] == "assistant":
                text = self.live.pop()[1] + text
            self.live.append(
                ("assistant", _short(text, 8192), {"phase": "commentary", "live": True})
            )
        elif kind in {"tool_call", "tool_call_update"}:
            title = update.get("title") or update.get("status") or update.get("kind")
            if not title:
                return
            self.live.append(("tool", _short(title, 512), {"live": True}))
        elif kind == "config_option_update":
            self.choices = _models(self.client.options)
        else:
            return
        self.live = self.live[-24:]
        self.live_revision += 1

    async def _permission(self, params):
        cancelled = {"outcome": {"outcome": "cancelled"}}
        tool = params.get("toolCall") or {}
        choices = [
            o for o in params.get("options", []) if o.get("kind") in {"allow_once", "reject_once"}
        ]
        options = {o["kind"]: o["optionId"] for o in choices}
        if not tool.get("title") or not options.get("allow_once") or len(options) != len(choices):
            return cancelled
        future = self.decision = asyncio.get_running_loop().create_future()

        async def submit(answer, check):
            check()
            if future.done():
                raise ValueError("request changed")
            future.set_result(options.get("allow_once" if answer else "reject_once"))

        prompt = Prompt(_short(tool["title"], 2048), submit)
        pending = self.requests.pending[self.grant["id"]]
        pending["permission"] = prompt
        self.requests.update_revision()
        closed = asyncio.create_task(self.client.proc.wait())
        try:
            await asyncio.wait((future, closed), return_when=asyncio.FIRST_COMPLETED)
            if not future.done() or not future.result():
                return cancelled
            return {"outcome": {"outcome": "selected", "optionId": future.result()}}
        finally:
            closed.cancel()
            self.decision = None
            pending.pop("permission", None)
            self.requests.update_revision()

    async def interrupt(self, start_queued=False):
        if not self.live_active:
            return {"state": "idle", "queued": 0}
        job = self.requests.jobs[self.grant["id"]]
        if self.decision and not self.decision.done():
            self.decision.set_result(None)
        await self.client.cancel()
        try:
            result = await asyncio.wait_for(asyncio.shield(job), 5)
        except asyncio.TimeoutError:
            # Stop only this turn's process tree. Its external effects remain uncertain.
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
            result = "failed"
        state = {"interrupted": "interrupted", "completed": "idle"}.get(result, "unknown")
        return {"state": state, "queued": 0}

    async def read(self, state):
        entries = [(m["role"], m["text"], m) for m in self.records]
        return state, entries + self.live

    async def models(self):
        return self.choices or {"models": []}

    def controls(self):
        return (
            ["interrupt"]
            + (["model"] if len(self.choices.get("models", [])) > 1 else [])
            + (["effort"] if len(self.choices.get("efforts", [])) > 1 else [])
        )

    async def send(self, state, text, key, check, model=None, effort=None):
        if not await asyncio.wait_for(self._open(check, model, effort), 30):
            return "rejected"
        self._submit(text, key, check)
        return "accepted"
