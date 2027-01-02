"""Local owner policy for the same commands invoked by an Agent."""

import re

from pydantic import Field

from . import catalog
from ._protocol import ID, Text
from .model import Model
from .store import LOCAL_SUBMIT


class Send(Model):
    to: str
    text: Text
    work: dict
    clientRequestId: ID
    threadId: ID | None = None
    newThread: bool = False


class Threads(Model):
    peer: str
    limit: int = Field(default=25, ge=1, le=50)
    before: int | None = Field(default=None, gt=0, lt=2**63)
    native: bool = False


async def owner_tool(node, method, params):
    """Called only after owner-key authentication. Never take an actor from input."""
    name = next((n for n, a in node.cfg.agents.items() if a.human), None)
    if not name:
        raise ValueError("no personal inbox on this Node")
    owner = f"{node.cfg.nodeId}/{name}"
    store = node.store

    if method == "wait_reply":

        def status(event_id):
            if not store.is_submission(owner, event_id):
                raise ValueError("unknown submission")
            return store.reply_status(owner, event_id)

        return await node.wait_for_status(status, **params)

    targets = {
        f"{node.cfg.nodeId}/{n}": n
        for n, agent in node.cfg.agents.items()
        if not agent.human
        and agent.chat_enabled
        and owner in agent.contacts
        and f"{node.cfg.nodeId}/{n}" in node.cfg.agents[name].contacts
    }
    if method == "list_peers":
        peers = node.operate(name, method, {})
        peers["peers"] = [p for p in peers["peers"] if p["address"] in targets]
        peers["rooms"] = []
        return peers
    if method not in {"send", "list_threads"}:
        raise ValueError("unknown local operation")
    data = (Send if method == "send" else Threads).model_validate(params)
    peer = data.to if method == "send" else data.peer
    if "/" not in peer:
        peer = f"{node.cfg.nodeId}/{peer}"
    agent = targets.get(peer)
    if not agent:
        raise ValueError("choose a local Agent with an enabled native runner and personal contact")
    if method == "list_threads":
        if not data.native:
            return store.threads(owner, peer, data.limit, data.before, clientSession=LOCAL_SUBMIT)
        offset = data.before or 0
        items = await catalog.bound_sessions(node, agent)
        end = offset + data.limit
        return {
            "threads": [
                {
                    "threadId": "ide-" + item["id"],
                    "title": item["title"],
                    "updatedAt": item["updatedAt"],
                }
                for item in items[offset:end]
            ],
            "nextBefore": end if end < len(items) else None,
        }
    if data.work.keys() - {"ttl"} or (data.threadId and data.newThread):
        raise ValueError("use work={} or work with ttl and select at most one thread")
    if (
        data.threadId
        and not re.fullmatch(r"ide-[a-f0-9]{64}", data.threadId)
        and not store.db.execute(
            "SELECT 1 FROM events WHERE owner=? AND peer=? AND client_session=? AND thread=?",
            (owner, peer, LOCAL_SUBMIT, data.threadId),
        ).fetchone()
    ):
        raise ValueError("unknown submission thread for this Agent")
    if agent not in node.workers or node.workers[agent].done():
        raise ValueError("runner unavailable")
    key = catalog.handle("submit", owner, data.clientRequestId)
    return node.operate(
        name,
        "send",
        {
            "to": peer,
            "text": data.text,
            "work": data.work,
            "clientSession": LOCAL_SUBMIT,
            "clientRequestId": key,
            "threadId": data.threadId or key,
        },
    )
