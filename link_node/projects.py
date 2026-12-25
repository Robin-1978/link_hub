"""Read and continue native sessions selected by an authorized device."""

import asyncio
import hashlib
import json
import logging

from websockets.exceptions import WebSocketException

from ._protocol import LIMIT, DevelopmentModels, DevelopmentReply, DevelopmentSend
from .project_adapters import PROVIDERS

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
            """SELECT s.* FROM development_grants s JOIN devices d ON d.id=s.device
            WHERE s.id=? AND d.id=? AND d.admin=1 AND d.writable=1""",
            (share, device),
        ).fetchone()
        if not row:
            raise PermissionError()
        return row

    grant = check()
    send = isinstance(query, DevelopmentSend)
    models = isinstance(query, DevelopmentModels)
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
        if query.model is None and query.effort is None:
            result = await adapter.send(state, query.text, key, check)
        else:
            result = await adapter.send(
                state,
                query.text,
                key,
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
            return await asyncio.wait_for(perform(client), 12)
        async with PROVIDERS[grant["provider"]](grant).connect() as adapter:
            return await asyncio.wait_for(perform(adapter), 12)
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
            return {"state": "unknown" if attempted else "offline"}
        return progress("offline", [])
