"""Short-lived, least-privilege MCP access for a single ACP turn."""

import base64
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
        self.node = node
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
        if method == "upload_attachment":
            allowed = {"id", "name", "mime", "size", "sha256", "offset", "data", "complete"}
            if set(params) - allowed:
                raise ValueError("invalid attachment upload")
            try:
                data = base64.b64decode(params.get("data", ""), validate=True)
            except (ValueError, TypeError):
                raise ValueError("invalid attachment data") from None
            metadata = {
                key: params[key]
                for key in ("id", "name", "mime", "size", "sha256")
                if key in params
            }
            return self.store.attachments.stage(
                owner,
                metadata,
                params.get("offset", 0),
                data,
                params.get("complete", False),
            )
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
        ttl = 3600
        response_policy = "required"
        if method == "send":
            work = params.get("work")
            if work is not None and (not isinstance(work, dict) or set(work) - {"capability", "ttl"}):
                raise ValueError("invalid work description")
            capability = work.get("capability", "project") if work is not None else None
            if capability is not None:
                response_policy = params.get("responsePolicy", "required")
                if response_policy != "required":
                    raise ValueError("work responses are always required")
                ttl = work.get("ttl", 3600)
                if type(ttl) is not int or not 1 <= ttl <= 604800:
                    raise ValueError("invalid work lifetime")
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
            else:
                kind = "message"
                response_policy = params.get("responsePolicy", "required")
                if response_policy not in {"required", "optional", "none"}:
                    raise ValueError("invalid response policy")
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
        elif method == "request_task":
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
            ttl=ttl,
            deadline=r["expiresAt"],
            parent=r["eventId"],
            origin=r["sender"] if capability else None,
            attachments=params.get("attachments"),
            responsePolicy=response_policy,
        )
        self.sent[sent["eventId"]] = to
        self.remaining -= 1
        if capability:
            self.delegated.add(to)
        if self.on_request and (capability or reply):
            self.on_request()
        return sent

    async def download_attachment(self, params):
        r = self.req
        task = self.store.task(r["to"], r["eventId"])
        if (
            task["status"] != "running"
            or task["version"] != self.version
            or time.monotonic() >= self.deadline
            or r["expiresAt"] <= time.time()
        ):
            raise ValueError("inactive turn")
        if set(params) - {"id", "offset", "limit"}:
            raise ValueError("invalid attachment download")
        return await self.node.read_attachment(
            r["to"],
            params.get("id"),
            params.get("offset", 0),
            params.get("limit", 49152),
        )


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
