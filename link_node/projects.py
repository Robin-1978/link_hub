"""Device-specific grants to already existing local sessions, issued only over owner IPC."""

import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Literal

from pydantic import Field
from websockets.exceptions import WebSocketException

from ._protocol import ID, LIMIT, DevelopmentReply, DevelopmentSend
from .events import new_id
from .model import Model
from .project_adapters import PROVIDERS

LOCAL = {"share-session", "unshare-session", "shared-sessions"}
UNAVAILABLE = (
    OSError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    asyncio.TimeoutError,
    WebSocketException,
)


class Grant(Model):
    provider: Literal["codex", "opencode"]
    native: ID
    title: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")
    directory: str
    executable: str
    device: ID | None = None


def shares(db, device):
    return [
        dict(r)
        for r in db.execute(
            "SELECT id,provider,title FROM project_shares WHERE device=? ORDER BY since", (device,)
        )
    ]


def _device(db, device):
    ids = [r[0] for r in db.execute("SELECT id FROM devices WHERE admin=1 AND writable=1")]
    if device is None and len(ids) == 1:
        return ids[0]
    if device not in ids:
        raise ValueError("请用 apps 查看管理员设备，使用 --device 指定一台手机")
    return device


async def local(db, operation, params):
    if operation == "shared-sessions":
        return {
            "shares": [
                dict(r)
                for r in db.execute(
                    "SELECT id,provider,title,device FROM project_shares ORDER BY since"
                )
            ]
        }
    if operation == "unshare-session":
        with db:
            if not db.execute("DELETE FROM project_shares WHERE id=?", (params["share"],)).rowcount:
                raise ValueError("未找到分享")
            db.execute("DELETE FROM project_receipts WHERE share=?", (params["share"],))
        return {"ok": True}
    if operation != "share-session":
        raise ValueError("unsupported operation")
    grant = Grant.model_validate(params).model_dump()
    device = grant["device"] = _device(db, grant["device"])
    directory = Path(grant["directory"])
    executable = Path(grant["executable"])
    if (
        not directory.is_absolute()
        or not directory.is_dir()
        or not executable.is_absolute()
        or not executable.is_file()
    ):
        raise ValueError("需要本机项目目录和可执行程序")
    grant["directory"] = str(directory.resolve())
    try:

        async def probe():
            async with PROVIDERS[grant["provider"]](grant).connect() as adapter:
                await adapter.verify()

        await asyncio.wait_for(probe(), 12)
    except UNAVAILABLE:
        raise ValueError("无法核对本机开发会话，请检查客户端、会话编号和项目目录") from None
    _device(db, device)
    with db:
        found = db.execute(
            "SELECT * FROM project_shares WHERE device=:device AND provider=:provider AND native=:native",
            grant,
        ).fetchone()
        if found:
            if any(found[k] != v for k, v in grant.items()):
                raise ValueError("请先取消原分享")
            return {"id": found["id"]}
        if len(shares(db, device)) >= 32:
            raise ValueError("请先清理未使用的分享")
        grant.update(id=new_id(), since=int(time.time() * 1000) + 1)
        db.execute(
            """INSERT INTO project_shares(id,device,provider,title,directory,executable,native,since)
            VALUES(:id,:device,:provider,:title,:directory,:executable,:native,:since)""",
            grant,
        )
    return {"id": grant["id"]}


def progress(state, entries):
    # Only displayable text. Never send the provider's raw frames or local identifiers.
    result = {"state": state, "messages": []}
    remaining = LIMIT - 17408
    for role, text in reversed(entries):
        if not isinstance(text, str) or not text.strip():
            continue
        part = {"role": role, "text": text if len(text) <= 8192 else text[:8191] + "…"}
        remaining -= len(json.dumps(part, ensure_ascii=False).encode()) + 4
        if remaining < 0 or len(result["messages"]) == 24:
            break
        result["messages"].append(part)
    result["messages"].reverse()
    return result


async def dispatch(node, device, query):
    db = node.store.db
    share = query.share

    def check():
        row = db.execute(
            """SELECT s.* FROM project_shares s JOIN devices d ON d.id=s.device
            WHERE s.id=? AND d.id=? AND d.admin=1 AND d.writable=1""",
            (share, device),
        ).fetchone()
        if not row:
            raise PermissionError()
        return row

    grant = check()
    send = isinstance(query, DevelopmentSend)
    reply = isinstance(query, DevelopmentReply)
    if send:
        digest = hashlib.sha256(query.text.encode()).hexdigest()
        key = hashlib.sha256((share + "/" + query.clientRequestId).encode()).hexdigest()
        found = db.execute(
            "SELECT digest,state FROM project_receipts WHERE share=? AND request=?", (share, key)
        ).fetchone()
        if found:
            if found["digest"] != digest:
                raise ValueError("request id already used")
            return {"state": found["state"]}
    attempted = False

    async def perform():
        nonlocal attempted
        async with PROVIDERS[grant["provider"]](grant).connect() as adapter:
            state = await adapter.verify()
            if reply:
                check()
                return await node.requests.reply(query, check)
            if not send:
                result = progress(*await adapter.read(state))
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
            result = await adapter.send(state, query.text, key, check)
            check()
            with db:
                db.execute(
                    "UPDATE project_receipts SET state=? WHERE share=? AND request=?",
                    (result, share, key),
                )
            return {"state": result}

    try:
        return await asyncio.wait_for(perform(), 12)
    except PermissionError:
        raise
    except UNAVAILABLE:
        if reply:
            return {"state": "unknown"}
        if send:
            return {"state": "unknown" if attempted else "offline"}
        return progress("offline", [])
