"""Read and continue native sessions selected by an authorized device."""

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path

from websockets.exceptions import WebSocketException

from ._protocol import (
    LIMIT,
    DevelopmentInterrupt,
    DevelopmentModels,
    DevelopmentReply,
    DevelopmentSend,
)
from .project_adapters import ACPProject
from .project_common import _short, queued_details
from .project_registry import PROVIDERS  # re-exported for local test adapters

log = logging.getLogger(__name__)

FINAL_PHASES = {"final", "final_answer"}

UNAVAILABLE = (
    OSError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    asyncio.TimeoutError,
    WebSocketException,
)


def recent_sessions(db, device, requests):
    """Limit subscriptions and snapshots, never delete history to close a watcher."""
    rows = db.execute(
        """SELECT id,agent,provider,title,directory,native,touched,
                  json_extract(messages,'$[#-1].turnStatus') AS last_outcome,
                  row_number() OVER (PARTITION BY source ORDER BY touched DESC) AS position
           FROM development_grants WHERE device=? ORDER BY touched DESC""",
        (device,),
    )
    for row in rows:
        if row["position"] <= 4 or requests.get(row["id"]) or requests.active(row["id"]):
            yield row


def shares(db, device, requests):
    result = []
    for row in recent_sessions(db, device, requests):
        item = {key: row[key] for key in ("id", "agent", "provider", "title")}
        if prompt := requests.get(row["id"]):
            item["pending"] = prompt.data["id"]
            item["state"] = "waiting"
        elif (active := requests.active(row["id"])) is not None:
            item["state"] = "running" if active else "idle"
        elif PROVIDERS[row["provider"]] is ACPProject:
            item["state"] = "failed" if row["last_outcome"] in ("failed", "running") else "idle"
        item["project"] = Path(row["directory"]).name[:80]
        item["updatedAt"] = row["touched"] // 1_000_000_000
        if PROVIDERS[row["provider"]] is ACPProject and ACPProject.local_only(row["native"]):
            item["historyOnly"] = True
        result.append(item)
    return result


def _device(db, device):
    ids = [r[0] for r in db.execute("SELECT id FROM devices WHERE admin=1 AND writable=1")]
    if device is None and len(ids) == 1:
        return ids[0]
    if device not in ids:
        raise ValueError("请用 apps 查看管理员设备，使用 --device 指定一台手机")
    return device


def _display_parts(entries):
    """Normalize provider rows without exposing provider-specific frames."""
    # Snapshots precede watcher updates. Replacing a value keeps its native position.
    parts = {}
    for position, entry in enumerate(entries):
        if len(entry) == 3:
            role, text, metadata = entry
        else:
            role, text = entry
            metadata = {}
        if not isinstance(text, str) or not text.strip():
            continue
        part = {"role": role, "text": text if len(text) <= 8192 else text[:8191] + "…"}
        if role == "user":
            part["origin"] = "native"
        if isinstance(metadata, dict):
            for key in (
                "entryId",
                "clientRequestId",
                "origin",
                "delivery",
                "kind",
                "path",
                "changeKind",
                "turnId",
                "turnStatus",
                "phase",
            ):
                value = metadata.get(key)
                if isinstance(value, str) and value:
                    part[key] = value
            if metadata.get("live") is True:
                part["live"] = True
            if isinstance(metadata.get("changes"), list):
                part["changes"] = metadata["changes"][:8]
        key = part.get("entryId", position)
        previous = parts.get(key)
        if previous:
            if previous.get("phase") in FINAL_PHASES:
                continue
            if part["role"] == "user" or previous["text"].startswith(part["text"]):
                part["text"] = previous["text"]
            part = previous | part
        parts[key] = part
    return parts.values()


def _turns(entries):
    """Keep each input and final answer together. Only the current turn has live rows."""
    turns, live = [], []
    for part in _display_parts(entries):
        role = part["role"]
        if role == "user":
            part.pop("live", None)
            turns.append([part])
            live.clear()
        elif role == "assistant" and part.get("phase") in FINAL_PHASES:
            part.pop("live", None)
            if turns:
                turns[-1][1:] = [part]
            else:
                turns.append([part])
            live.clear()
        else:
            live.append(part)
    if not turns:
        # A bounded provider page may begin after the input.
        turns = [[row] for row in live if row["role"] == "assistant" and not row.get("live")]
        live = [row for row in live if row.get("live") or row["role"] != "assistant"]
    latest = next((row for row in reversed(live) if row["role"] == "assistant"), None)
    return turns, [row for row in live if row["role"] != "assistant" or row is latest]


def _wire_size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()) + 1


def progress(state, entries, **extra):
    """Allocate the wire budget once, newest turn first. Emit only in native order."""
    turns, activity = _turns(entries)
    result = {"state": state, "messages": [], "live": [], **extra}
    # Include the queue and permission form in the frame budget. Leave room for RPC.
    if _wire_size(result.get("queue", [])) > 16384:
        for item in result["queue"]:
            item["text"] = _short(item["text"], 240)
    remaining = LIMIT - 512 - _wire_size(result)
    history, live = result["messages"], result["live"]
    if turns:
        current = turns.pop()
        history.extend(current)
        remaining -= _wire_size(current)
    if state in {"running", "waiting"}:
        for row in reversed(activity[-24:]):
            size = _wire_size(row)
            if "changes" in row and size > remaining:
                # The file title can still fit when the entire diff cannot.
                row = {k: v for k, v in row.items() if k != "changes"}
                row["text"] = _short(row["text"], 512) + "…"
                size = _wire_size(row)
            if size > remaining:
                break
            live.append(row)
            remaining -= size
        live.reverse()
    for turn in reversed(turns):
        size = _wire_size(turn)
        if len(history) + len(turn) > 24 or size > remaining:
            break
        history[:0] = turn
        remaining -= size
    return result


def unavailable_reason(error):
    """Translate a local adapter failure into an actionable phone message."""
    if isinstance(error, asyncio.TimeoutError):
        return "原生客户端响应超时，请检查电脑上的登录状态"
    if isinstance(error, FileNotFoundError):
        return "原生客户端未安装，或可执行文件路径无效"
    if isinstance(error, WebSocketException):
        return "原生客户端连接已断开，请检查客户端是否仍在运行"
    if isinstance(error, ValueError):
        return "原生客户端拒绝了请求，或当前登录状态不可用"
    if isinstance(error, OSError):
        return "无法启动原生客户端，请检查本机配置"
    return "原生客户端暂时不可用，请在电脑上检查登录状态"


async def materialize_attachments(node, device, grant, attachments):
    """Copy phone uploads into a project-local inbox for native tools."""
    if not attachments:
        return []
    owner_row = node.store.db.execute("SELECT owner FROM devices WHERE id=?", (device,)).fetchone()
    if not owner_row:
        raise PermissionError()
    owner = f"{node.cfg.nodeId}/{owner_row['owner']}"
    root = Path(grant["directory"]) / ".link" / "attachments"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    ignore = root / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n!.gitignore\n", encoding="utf-8")
    cutoff = time.time() - 7 * 86400
    for old in root.iterdir():
        try:
            if (
                re.match(r"^[a-f0-9]{32}-", old.name)
                and old.is_file()
                and old.stat().st_mtime < cutoff
            ):
                old.unlink()
        except OSError:
            continue
    paths = []
    for value in attachments:
        meta = node.store.attachments.metadata(value)
        row = node.store.attachments.row(owner, meta.id)
        if row["state"] != "ready" or node.store.attachments._json(row) != meta.model_dump():
            raise ValueError("attachment is not available for this development session")
        source = Path(row["path"])
        if not source.is_file():
            raise ValueError("attachment file is unavailable")
        name = re.sub(r"[^A-Za-z0-9._ -]", "_", meta.name).strip(" .") or "attachment"
        target = root / f"{meta.id}-{name}"
        await asyncio.to_thread(shutil.copyfile, source, target)
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        paths.append(target.relative_to(grant["directory"]).as_posix())
    return paths


async def dispatch(node, device, query):
    db = node.store.db
    share = query.share

    def check():
        row = db.execute(
            """SELECT s.* FROM development_grants s JOIN devices d ON d.id=s.device
            WHERE s.id=? AND d.id=? AND d.admin=1 AND d.writable=1""",
            (share, device),
        ).fetchone()
        if not row:
            raise PermissionError()
        return row

    grant = dict(check())
    # Generic ACP projections persist their bounded Link-side transcript in
    # the Node database. Native Codex/OpenCode adapters ignore this handle.
    grant["_db"] = db
    send = isinstance(query, DevelopmentSend)
    models = isinstance(query, DevelopmentModels)
    interrupt = isinstance(query, DevelopmentInterrupt)
    reply = isinstance(query, DevelopmentReply)
    if send:
        if query.attachments and len(query.attachments) > 8:
            raise ValueError("too many attachments")
        digest = hashlib.sha256(
            (query.text + "\0" + json.dumps(query.attachments or [], sort_keys=True)).encode()
        ).hexdigest()
        key = hashlib.sha256((share + "/" + query.clientRequestId).encode()).hexdigest()
        found = db.execute(
            "SELECT digest,state FROM project_receipts WHERE share=? AND request=?", (share, key)
        ).fetchone()
        if found:
            if found["digest"] != digest:
                raise ValueError("request id already used")
            return {"state": found["state"]}
    attempted = False

    async def perform(adapter):
        nonlocal attempted
        # A preceding write may have advanced the ACP transcript or native id.
        grant.update(check())
        state = await adapter.verify()
        if reply:
            check()
            return await node.requests.reply(query, check)
        if models:
            result = await adapter.models()
            check()
            return result
        if interrupt:
            check()
            result = await adapter.interrupt(query.startQueued)
            check()
            return result
        if not send:
            state, entries = await adapter.read(state)
            queued, steers = (
                await adapter.pending_inputs() if hasattr(adapter, "pending_inputs") else ([], [])
            )
            # Provider queue entries stay separate from the authoritative transcript.
            if queued and state == "idle":
                state = "waiting"
            result = {
                "controls": adapter.controls()
                if isinstance(adapter, ACPProject)
                else ["model", "effort", "interrupt", "steer"]
            }
            if queued:
                result["queued"] = len(queued)
                result["queue"] = queued_details(queued[-8:])
            if steers:
                result["steerPending"] = len(steers)
                latest = steers[-1]
                if text := latest.get("text"):
                    result["steerPreview"] = _short(text, 500)
            check()
            if prompt := node.requests.get(share):
                state = "waiting"
                result["prompt"] = prompt.data
            return progress(state, entries, **result)
        if isinstance(adapter, ACPProject) and adapter.live_active:
            # Generic ACP has no provider queue. Never drop a second prompt
            # or claim it ran when the first turn is still active.
            return {"state": "busy"}
        check()
        # Record uncertainty before submission. Never replay a prompt after a
        # disconnect, an ambiguous provider response, or a Node restart.
        with db:
            if not db.execute(
                "INSERT OR IGNORE INTO project_receipts VALUES(?,?,?,'unknown')",
                (share, key, digest),
            ).rowcount:
                return {"state": "unknown"}
        attempted = True
        text = query.text
        if query.attachments:
            paths = await materialize_attachments(node, device, grant, query.attachments)
            text += "\n\n附件已保存到项目目录，请使用原生工具查看或处理：\n" + "\n".join(
                f"- {path}" for path in paths
            )
        # ``key`` is an internal receipt key and intentionally changes the
        # request id into a non-reversible database scope.  The native
        # adapters must receive the original client id so that a later read
        # can match the authoritative user message to the phone's pending
        # row.  Sending the receipt hash here made every native message look
        # like a second, unrelated message in the app.
        native_key = query.clientRequestId
        if query.model is None and query.effort is None:
            result = await adapter.send(state, text, native_key, check)
        else:
            result = await adapter.send(
                state,
                text,
                native_key,
                check,
                model=query.model,
                effort=query.effort,
            )
        check()
        with db:
            db.execute(
                "UPDATE development_sessions SET touched=? WHERE id=?", (time.time_ns(), share)
            )
            db.execute(
                "UPDATE project_receipts SET state=? WHERE share=? AND request=?",
                (result, share, key),
            )
        return {"state": result}

    try:
        return await node.requests.execute(grant, perform, write=send or interrupt or reply)
    except PermissionError:
        raise
    except UNAVAILABLE as error:
        log.warning(
            "native project request unavailable share=%s provider=%s operation=%s error=%s",
            share,
            grant["provider"],
            type(query).__name__,
            type(error).__name__,
        )
        if reply or interrupt:
            return {"state": "unknown"}
        if send:
            result = {"state": "unknown" if attempted else "offline"}
            if not attempted:
                result["reason"] = unavailable_reason(error)
            return result
        # A slow local provider is still reachable. Do not turn a request
        # timeout into an offline device because that hides the real state and
        # makes the phone offer a misleading reconnect action.
        result = progress("unknown" if isinstance(error, asyncio.TimeoutError) else "offline", [])
        result["reason"] = unavailable_reason(error)
        return result
