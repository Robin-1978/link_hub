"""Shared projections for local, user-selected native sessions."""

import asyncio
import json
import logging
import os
import contextlib
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .adapters import acp, adapter_command
from .processes import hidden_process_kwargs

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
            metadata = {"origin": "native", "delivery": "queued"}
            request = _request_id(item)
            if isinstance(request, str) and request:
                metadata["clientRequestId"] = request
            result.append(("user", text, metadata))
    return result


def queued_details(items, limit=8):
    """Return queue text plus the opaque client id used for reconciliation."""
    result = []
    for item in items:
        text = _queued_text(item)
        if not text:
            continue
        value = {"text": text}
        request = _request_id(item)
        if isinstance(request, str) and request:
            value["clientRequestId"] = request
        value["delivery"] = "queued"
        value["origin"] = "native"
        result.append(value)
        if len(result) >= limit:
            break
    return result


def _request_id(item):
    """Return the opaque request id attached to a native queue item."""
    if not isinstance(item, dict):
        return None
    for key in ("clientUserMessageId", "clientId"):
        value = item.get(key)
        if isinstance(value, str) and value:
            return value
    value = item.get("id")
    if isinstance(value, str) and value.startswith("msg_") and len(value) > 4:
        return value[4:]
    return None


def queued_summaries(items, limit=8):
    """Return bounded, user-readable text for native inputs waiting in queue."""
    result = []
    for item in items:
        text = _queued_text(item)
        if text:
            result.append(_short(text, 500))
        if len(result) >= limit:
            break
    return result


def codex_display(item):
    """Map persisted Codex items to safe, readable progress entries."""
    kind = item.get("type")
    if kind == "userMessage":
        text = "\n".join(
            p.get("text", "") for p in item.get("content", []) if p.get("type") == "text"
        )
        metadata = {"origin": "native"}
        request = _request_id(item)
        if isinstance(request, str) and request:
            metadata["clientRequestId"] = request
        return [("user", _short(text), metadata)]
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
        safe_changes = []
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
            diff = _short(str(diff), 6000) if diff else ""
            rendered.append(title + ("\n" + diff if diff else ""))
            safe_changes.append(
                {
                    "path": _short(str(path), 512),
                    "changeKind": _short(str(change_kind), 32) if change_kind else "update",
                    "diff": diff,
                }
            )
        return [
            (
                "tool",
                "修改文件\n" + _short("\n\n".join(rendered) or "文件变更"),
                {"kind": "file_change", "changes": safe_changes[:8]},
            )
        ]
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
        session = _AcpSession(native)
        try:
            result = await acp(proc, Path(self.grant["directory"]), text, [], session=session)
            check()
            # ACP agents without resume support still get a stable Link-side
            # session key. Their next turn starts a fresh ACP context, while
            # the Link work history remains continuous and explicit.
            native_id = session.id or f"link-{uuid.uuid4().hex}"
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
                safe.append({"role": role, "text": _short(text, 8192)})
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
        return state, [
            (item.get("role", "assistant"), item.get("text", ""))
            for item in self._decode(self.grant.get("messages"))
            if isinstance(item, dict)
        ]

    async def queued(self):
        return []

    async def models(self):
        return {"models": []}

    async def interrupt(self):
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
        **hidden_process_kwargs(),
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

from .codex_adapter import Codex  # noqa: E402  (provider modules import shared helpers)
from .opencode_adapter import OpenCode  # noqa: E402

PROVIDERS = {
    "codex": Codex,
    "opencode": OpenCode,
    "claude": ACPProject,
    "pi": ACPProject,
    "cursor": ACPProject,
    "grok-build": ACPProject,
}
