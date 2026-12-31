"""Provider-backed projections for local, user-selected sessions."""

import asyncio
import contextlib
import json
import re
import time
import uuid
from pathlib import Path

from .adapters import acp, adapter_command
from .processes import hidden_process_kwargs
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

# Keep the shared projection helpers importable from this module for the
# existing test and catalog surface while their implementation lives in the
# dependency-free common module.
__all__ = [
    "Entry",
    "ACPProject",
    "_queued_entries",
    "_short",
    "check_project",
    "cli",
    "codex_display",
    "queued_details",
    "queued_summaries",
]


class _AcpSession:
    def __init__(self, native=None):
        self.id = native

    def remember(self, native_id):
        if not isinstance(native_id, str) or not native_id or len(native_id) > 512:
            raise ValueError("invalid ACP session")
        if self.id is not None and self.id != native_id:
            raise ValueError("unexpected ACP session")
        self.id = native_id


class ACPProject:
    """Small persistent project projection for ACP-only clients.

    Codex and OpenCode keep their provider-owned history and queues. Generic
    ACP clients do not expose a common history API, so Link stores only the
    bounded text returned by each completed prompt and keeps the ACP session
    id for resume. The client still owns its tools, MCP and model context.
    """

    def __init__(self, grant):
        self.grant = grant
        self._initial = []

    def connect(self):
        return _AcpContext(self)

    async def entries(self):
        db = self.grant.get("_db")
        source = self.grant.get("id")
        seen = False
        if db is not None and source:
            rows = db.execute(
                "SELECT directory,native,title,touched FROM development_sessions "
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
        return "idle"

    def _command(self):
        return adapter_command(self.grant["provider"], self.grant["executable"])

    @staticmethod
    def local_only(native):
        return bool(native and re.fullmatch(r"link-[a-f0-9]{32}", native))

    async def _prompt(self, text, native, check):
        check()
        proc = await asyncio.create_subprocess_exec(
            *self._command(),
            cwd=self.grant["directory"],
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            **hidden_process_kwargs(),
        )
        session = _AcpSession(None if self.local_only(native) else native)
        try:
            result = await acp(proc, Path(self.grant["directory"]), text, [], session=session)
            check()
            # ACP agents without resume support still get a stable Link-side
            # session key. Their next turn starts a fresh ACP context, while
            # the Link work history remains continuous and explicit.
            native_id = session.id or native or f"link-{uuid.uuid4().hex}"
            return _short(result.get("text", ""), 8192), native_id
        finally:
            with contextlib.suppress(ProcessLookupError):
                proc.terminate()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(proc.wait(), 1)
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()

    @staticmethod
    def _decode(value):
        try:
            result = json.loads(value or "[]")
        except (TypeError, ValueError):
            return []
        return result if isinstance(result, list) else []

    def _save(self, entries):
        db = self.grant.get("_db")
        share = self.grant.get("id")
        if db is None or not share:
            return
        safe = []
        for role, text, *metadata in entries:
            if role not in {"user", "assistant", "progress", "tool"}:
                continue
            if isinstance(text, str) and text.strip():
                item = {"role": role, "text": _short(text, 8192)}
                if role == "assistant":
                    item["phase"] = "final"
                safe.append(item)
        old = self._decode(self.grant.get("messages"))
        merged = (old + safe)[-120:]
        with db:
            db.execute(
                "UPDATE development_sessions SET messages=?,touched=? WHERE id=?",
                (json.dumps(merged, ensure_ascii=False), time.time_ns(), share),
            )
        self.grant["messages"] = json.dumps(merged, ensure_ascii=False)

    async def start(self, text, key, check):
        answer, native = await self._prompt(text, None, check)
        self._initial = [("user", text), ("assistant", answer)] if answer else [("user", text)]
        return native

    async def persist_initial(self, share):
        self.grant["id"] = share
        self._save(self._initial)

    async def read(self, state):
        entries = []
        for item in self._decode(self.grant.get("messages")):
            if not isinstance(item, dict):
                continue
            role = item.get("role", "assistant")
            metadata = {"phase": "final"} if role == "assistant" else {}
            entries.append((role, item.get("text", ""), metadata))
        return state, entries

    async def queued(self):
        return []

    async def models(self):
        return {"models": []}

    async def interrupt(self, start_queued=False):
        return {"state": "idle", "queued": 0}

    async def send(self, state, text, key, check, model=None, effort=None):
        if model is not None or effort is not None:
            raise ValueError("generic ACP client manages its own model settings")
        answer, native = await self._prompt(text, self.grant.get("native"), check)
        db = self.grant.get("_db")
        if db is not None and self.grant.get("id"):
            with db:
                db.execute(
                    "UPDATE development_sessions SET native=?,touched=? WHERE id=?",
                    (native, time.time_ns(), self.grant["id"]),
                )
        self.grant["native"] = native
        self._save([("user", text), ("assistant", answer)])
        return "accepted"


class _AcpContext:
    def __init__(self, adapter):
        self.adapter = adapter

    async def __aenter__(self):
        return self.adapter

    async def __aexit__(self, *exc):
        return False
