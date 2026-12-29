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
from .project_common import queued_details
from .project_registry import PROVIDERS

log = logging.getLogger(__name__)

UNAVAILABLE = (
    OSError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    asyncio.TimeoutError,
    WebSocketException,
)


def shares(db, device):
    return [
        dict(r)
        for r in db.execute(
            "SELECT id,agent,provider,title FROM development_grants WHERE device=? ORDER BY touched DESC",
            (device,),
        )
    ]


def _device(db, device):
    ids = [r[0] for r in db.execute("SELECT id FROM devices WHERE admin=1 AND writable=1")]
    if device is None and len(ids) == 1:
        return ids[0]
    if device not in ids:
        raise ValueError("请用 apps 查看管理员设备，使用 --device 指定一台手机")
    return device


def progress(state, entries):
    # Only displayable text. Never send provider frames or private identifiers.
    result = {"state": state, "messages": []}
    parts = []
    for entry in entries:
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
            ):
                if isinstance(metadata.get(key), str) and metadata[key]:
                    part[key] = metadata[key]
            if isinstance(metadata.get("changes"), list):
                part["changes"] = metadata["changes"][:8]
        parts.append(part)

    # An active Codex turn can contain hundreds of reasoning and tool items
    # after one user input.  Taking only the final 24 items drops that input
    # from the phone timeline.  Keep the latest user entries first, then fill
    # the remaining slots with the newest output while preserving order.
    keep = {index for index, part in enumerate(parts) if part["role"] == "user"}
    if len(keep) > 24:
        keep = set(sorted(keep)[-24:])
    for index in range(len(parts) - 1, -1, -1):
        if len(keep) >= 24:
            break
        keep.add(index)
    remaining = LIMIT - 17408
    for index in sorted(keep):
        part = parts[index]
        size = len(json.dumps(part, ensure_ascii=False).encode()) + 4
        if size > remaining:
            continue
        remaining -= size
        result["messages"].append(part)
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
            if old.is_file() and old.stat().st_mtime < cutoff:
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
            result = await adapter.interrupt()
            check()
            return result
        if not send:
            state, entries = await adapter.read(state)
            queued = await adapter.queued() if hasattr(adapter, "queued") else []
            if queued:
                # Keep the provider queue separate from the native transcript.
                # The client renders these inputs in its waiting area until a
                # later read places them in the authoritative session history.
                if state == "idle":
                    state = "waiting"
            result = progress(state, entries)
            if queued:
                result["queued"] = len(queued)
                result["queue"] = queued_details(queued)
            check()
            if prompt := node.requests.get(share):
                result.update(state="waiting", prompt=prompt.data)
            return result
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
                "UPDATE project_receipts SET state=? WHERE share=? AND request=?",
                (result, share, key),
            )
        return {"state": result}

    try:
        client = await node.requests.ensure(grant)
        if client:
            # Native project operations are state queries or submissions, not
            # short RPCs.  The adapter owns its connection timeout and returns
            # a durable state.  Do not translate a long-running local Agent
            # into an ``offline`` result at the Node boundary.
            return await perform(client)
        async with PROVIDERS[grant["provider"]](grant).connect() as adapter:
            return await perform(adapter)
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
        if reply:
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
