"""Shared helpers for provider-backed development sessions."""

import asyncio
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

from .processes import hidden_process_kwargs


@dataclass(frozen=True)
class Entry:
    directory: str
    native: str | None
    title: str | None
    updated: int


def _short(value, limit=6000):
    text = value if isinstance(value, str) else str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def stable_entry_id(item, namespace, suffix=None):
    """Return an opaque identifier that stays with one native transcript item.

    Provider item ids are deliberately hashed before they cross the Node
    boundary.  This gives the App a stable key for local UI state without
    exposing provider internals.  The content fallback is only for older
    providers that do not return an item id.
    """
    value = item if isinstance(item, dict) else {}
    ident = next(
        (
            value.get(key)
            for key in ("id", "itemId", "clientUserMessageId", "clientId")
            if isinstance(value.get(key), (str, int)) and str(value.get(key))
        ),
        None,
    )
    if ident is None:
        fallback = {
            key: value.get(key)
            for key in ("type", "text", "summaryText", "command", "query")
            if value.get(key) is not None
        }
        ident = json.dumps(fallback, ensure_ascii=False, sort_keys=True, default=str)
    source = f"{namespace}\0{ident}"
    if suffix is not None:
        source += f"\0{suffix}"
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    return f"{namespace}:{digest[:32]}"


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


def codex_question_reply(item):
    """Recognize only a complete Codex async answer, never a quoted tag."""
    match item.get("content"):
        case [{"type": "text", "text": str(raw)}]:
            text = raw.strip()
        case _:
            return None
    start = "<send_user_message_question_reply>"
    end = "</send_user_message_question_reply>"
    if not text.startswith(start) or not text.endswith(end):
        return None
    try:
        replies = json.loads(text[len(start) : -len(end)])
        if not isinstance(replies, list) or not replies:
            return None
        answers = []
        for reply in replies:
            if not isinstance(reply["question"], str) or not isinstance(reply["answer"], str):
                return None
            match json.loads(reply["questionItemId"]):
                case ["request_user_input_async", str(call), index] if (
                    call and type(index) is int and index >= 0
                ):
                    answers.append(reply["answer"].strip())
                case _:
                    return None
        return " · ".join(filter(None, answers))
    except (KeyError, TypeError, ValueError, RecursionError):
        return None


def codex_display(item):
    """Map persisted Codex items to safe, readable progress entries."""
    kind = item.get("type")
    entry_id = stable_entry_id(item, "codex")

    def metadata(**extra):
        result = {"entryId": entry_id}
        result.update({key: value for key, value in extra.items() if value is not None})
        return result

    if kind == "userMessage":
        if (answer := codex_question_reply(item)) is not None:
            text = "已答复 · " + answer if answer else "已答复"
            return [("progress", _short(text, 500), metadata())]
        text = "\n".join(
            p.get("text", "") for p in item.get("content", []) if p.get("type") == "text"
        )
        values = metadata(origin="native")
        request = _request_id(item)
        if isinstance(request, str) and request:
            values["clientRequestId"] = request
        return [("user", _short(text), values)]
    if kind == "agentMessage":
        return [
            (
                "assistant",
                _short(item.get("text", "")),
                metadata(phase=item.get("phase")),
            )
        ]
    if kind == "reasoning":
        summary = "\n".join(item.get("summary") or [])
        if not summary:
            summary = item.get("summaryText") or ""
        return [("progress", "思考摘要\n" + _short(summary), metadata())] if summary else []
    if kind == "plan":
        return [("progress", "计划\n" + _short(item.get("text", "")), metadata())]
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
        return [("tool", text, metadata())]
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
                {
                    **metadata(),
                    "kind": "file_change",
                    "changes": safe_changes[:8],
                },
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
        return [("tool", text, metadata())]
    if kind == "webSearch":
        return [("tool", "搜索\n" + _short(item.get("query", "")), metadata())]
    if kind == "subAgentActivity":
        return [("progress", "子 Agent 正在工作", metadata())]
    if kind == "sleep":
        return [("progress", "等待中", metadata())]
    if kind == "contextCompaction":
        return [("progress", "正在整理上下文", metadata())]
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
