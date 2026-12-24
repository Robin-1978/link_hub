"""Short-lived, least-privilege MCP access for a single ACP turn."""

import json
import secrets
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from .events import Event


class Turn:
    def __init__(self, node, job, contacts, timeout, on_request=None):
        self.store = node.store
        self.req = job["request"]
        self.version = job["version"]
        self.contacts = contacts
        self.deadline = time.monotonic() + timeout
        self.sent = {}
        self.remaining = 8 - self.store.sent_count(self.req["to"], self.req["eventId"])
        self.delegated = set()
        self.on_request = on_request
        self.previous = {}
        for row in self.store.children(self.req["to"], self.req["eventId"]):
            event = Event.model_validate_json(row["body"])
            if event.capability not in contacts.get(event.to, []):
                raise ValueError("prior delegation no longer authorized")
            self.previous[event.to] = event
            self.sent[event.eventId] = event.to

    def call(self, method, params):
        r = self.req
        store = self.store
        owner = r["to"]
        task = store.task(owner, r["eventId"])
        if (
            task["status"] != "running"
            or task["version"] != self.version
            or time.monotonic() >= self.deadline
            or r["expiresAt"] <= time.time()
        ):
            raise ValueError("inactive turn")
        if method == "list_peers":
            return {
                "self": owner,
                "peers": [
                    {"address": peer, "allowedOutgoingTasks": skills}
                    for peer, skills in self.contacts.items()
                ],
            }
        if method == "read_inbox":
            return store.replies(owner, r, self.sent, params.get("cursor", 0))
        if method == "read_evidence":
            if params.keys() - {"cursor"}:
                raise ValueError("task scope is fixed")
            return store.evidence(r, params.get("cursor", 0))

        to = params.get("to")
        if to not in self.contacts:
            raise ValueError("recipient not allowed or turn limit reached")
        reply = params.get("replyTo")
        capability = None
        if method == "request_task":
            capability = params.get("capability", "project")
            if capability not in self.contacts[to] or to in self.delegated:
                raise ValueError("delegation not allowed or already requested")
            if to in self.previous:
                prior = self.previous[to]
                if prior.capability != capability or prior.text != params["text"]:
                    raise ValueError("existing subtask for this peer, check read_inbox")
                self.delegated.add(to)
                return {
                    "eventId": prior.eventId,
                    "threadId": prior.threadId,
                    "caseId": prior.caseId,
                    "recipients": [to],
                }
            kind = "request_task"
            reply = r["eventId"]
        elif method == "send_message":
            kind = params.get("kind", "message")
            if kind not in {"message", "question", "evidence", "proposal"}:
                raise ValueError("invalid message kind")
            if reply is None and to == r["sender"]:
                reply = r["eventId"]
            targets = {r["eventId"]: r["sender"], **self.sent}
            if reply and reply not in targets:
                for child in store.children(owner, r["eventId"]):
                    if child["reply"] and child["id"] in self.sent:
                        question = Event.model_validate_json(child["reply"])
                        if question.kind == "question":
                            targets[question.eventId] = child["peer"]
            if reply is not None and targets.get(reply) != to:
                raise ValueError("unknown reply target")
        else:
            raise ValueError("tool unavailable during this turn")

        # Never let the model choose identity, room, conversation or deadline.
        if self.remaining <= 0:
            raise ValueError("turn limit reached")
        sent = store.send(
            owner,
            to,
            params["text"],
            kind,
            threadId=r["threadId"],
            caseId=r["caseId"],
            replyTo=reply,
            capability=capability,
            deadline=r["expiresAt"],
            parent=r["eventId"],
            origin=r["sender"] if capability else None,
        )
        self.sent[sent["eventId"]] = to
        self.remaining -= 1
        if capability:
            self.delegated.add(to)
        if self.on_request and (capability or reply):
            self.on_request()
        return sent


class ChatTurn:
    """Short-lived local capability scope for an automatic chat reply.

    The chat runner gets one explicitly allowlisted read-only capability.  It
    cannot address peers, create tasks, or open the host shell.
    """

    def __init__(self, node):
        self.node = node

    def call(self, method, params):
        if params:
            raise ValueError("chat capability does not accept arguments")
        if method == "system_resources":
            return self.node.system_resources()
        raise ValueError("tool unavailable during chat")


@contextmanager
def mcp_servers(node, job, runner, timeout, on_request=None):
    config = runner.linkMcp
    # A linked follow-up is a leaf. Don't let automatic forwarding form a cycle.
    contacts = config.allowed(job["request"]) if config else {}
    if not contacts:
        if node.store.children(job["request"]["to"], job["taskId"]):
            raise ValueError("no permission to resume delegated work")
        yield []
        return
    command = shutil.which(config.argv[0])
    if not command:
        raise ValueError("link_mcp command unavailable")
    token = secrets.token_urlsafe(32)
    profile = {"socket": str(node.home.resolve() / "node.sock"), "token": token, "scope": "task"}
    # Close the writer before MCP opens the profile, including on Windows.
    f = tempfile.NamedTemporaryFile(mode="w", dir=node.home, prefix=".turn-", delete=False)
    try:
        with f:
            json.dump(profile, f)
        node.turns[token] = Turn(node, job, contacts, timeout, on_request)
        try:
            yield [
                {
                    "name": "link",
                    "command": str(Path(command).absolute()),
                    "args": [*config.argv[1:], f.name],
                    "env": [],
                }
            ]
        finally:
            del node.turns[token]
    finally:
        Path(f.name).unlink(missing_ok=True)


@contextmanager
def chat_mcp_servers(node):
    """Expose the bounded local status capability to a chat runner."""
    command = shutil.which("link_mcp")
    if not command:
        # Keep ordinary chat working on a Node installation that deliberately
        # omits the optional MCP package. The agent simply cannot inspect host
        # resources in that configuration.
        yield []
        return
    token = secrets.token_urlsafe(32)
    profile = {
        "socket": str(node.home.resolve() / "node.sock"),
        "token": token,
        "scope": "chat",
    }
    f = tempfile.NamedTemporaryFile(mode="w", dir=node.home, prefix=".chat-", delete=False)
    try:
        with f:
            json.dump(profile, f)
        node.turns[token] = ChatTurn(node)
        try:
            yield [
                {
                    "name": "link",
                    "command": str(Path(command).absolute()),
                    "args": [f.name],
                    "env": [],
                }
            ]
        finally:
            node.turns.pop(token, None)
    finally:
        Path(f.name).unlink(missing_ok=True)
