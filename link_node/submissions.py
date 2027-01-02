"""One local owner command feeds the existing Agent work queue."""

from pydantic import Field

from . import catalog
from ._protocol import ID, Name, Text
from .events import new_id
from .model import Model
from .store import LOCAL_SUBMIT


class Submit(Model):
    agent: Name
    text: Text
    requestId: ID = Field(default_factory=new_id)
    threadId: ID | None = None
    sessionId: ID | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    ttl: int = 3600


class Sessions(Model):
    agent: Name
    native: bool = False
    cursor: int | None = Field(default=None, gt=0, lt=2**63)


class Result(Model):
    eventId: ID


async def local_action(node, operation, payload):
    name = next((n for n, a in node.cfg.agents.items() if a.human), None)
    if not name:
        raise ValueError("no personal inbox on this Node")
    owner = f"{node.cfg.nodeId}/{name}"
    store = node.store
    if operation == "result":
        event = Result.model_validate_json(payload).eventId
        if not store.is_submission(owner, event):
            raise ValueError("unknown submission")
        return node.operate(name, "wait_reply", {"eventId": event})
    data = (Sessions if operation == "sessions" else Submit).model_validate_json(payload)
    agent = node.cfg.agents.get(data.agent)
    peer = f"{node.cfg.nodeId}/{data.agent}"
    if (
        not agent
        or agent.human
        or not agent.chat_enabled
        or owner not in agent.contacts
        or peer not in node.cfg.agents[name].contacts
    ):
        raise ValueError("choose a local Agent with an enabled native runner and personal contact")
    if operation == "sessions":
        if data.native:
            offset = data.cursor or 0
            items = await catalog.bound_sessions(node, data.agent)
            page = catalog.page(items, offset)
            return {"items": page["items"], "next": offset + catalog.PAGE if page["more"] else None}
        page = store.threads(owner, peer, before=data.cursor, clientSession=LOCAL_SUBMIT)
        return {"items": page["threads"], "next": page["nextBefore"]}
    if data.sessionId and data.threadId:
        raise ValueError("select either a thread or a native session")
    if (
        data.threadId
        and not store.db.execute(
            "SELECT 1 FROM events WHERE owner=? AND peer=? AND client_session=? AND thread=?",
            (owner, peer, LOCAL_SUBMIT, data.threadId),
        ).fetchone()
    ):
        raise ValueError("unknown submission thread for this Agent")
    if data.agent not in node.workers or node.workers[data.agent].done():
        raise ValueError("runner unavailable")
    key = catalog.handle("submit", owner, data.requestId)
    thread = "ide-" + data.sessionId if data.sessionId else data.threadId or key
    receipt = node.operate(
        name,
        "send",
        {
            "to": peer,
            "text": data.text,
            "work": {"ttl": data.ttl},
            "clientSession": LOCAL_SUBMIT,
            "clientRequestId": key,
            "threadId": thread,
        },
    )
    return dict(receipt, requestId=data.requestId)
