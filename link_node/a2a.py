"""A small, provider-neutral A2A work model.

The Link event log is the durable source of truth.  This module only provides
the internal A2A-aligned vocabulary and deterministic projections used by the
Node boundary.
It deliberately does not start a model, own a native session, or duplicate
MCP.  Those responsibilities stay with the configured Node adapters.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Literal

from pydantic import Field, model_validator

from .events import Event
from .model import Model


A2A_STATES = {
    "approval": "submitted",
    "ready": "submitted",
    "running": "working",
    "completed": "completed",
    "canceled": "canceled",
    "blocked": "input-required",
    "waiting": "input-required",
    "waiting_children": "working",
    "expired": "failed",
}
TERMINAL_STATES = {"completed", "failed", "canceled", "rejected"}
_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}$")
ID_HASH_LENGTH = 40
WORK_TYPES = {
    "message": "message",
    "question": "input_required",
    "proposal": "message",
    "evidence": "artifact",
    "request_task": "task",
    "started": "progress",
    "result": "result",
    "blocked": "error",
    "canceled": "cancelled",
}
WORK_STATES = {
    "queued",
    "received",
    "running",
    "waiting_input",
    "waiting_approval",
    "completed",
    "failed",
    "cancelled",
    "unknown",
    "approval",
    "ready",
    "waiting",
    "waiting_children",
    "expired",
}

# Link keeps a few operational states that are more specific than the public
# Work vocabulary. Normalize them at the projection boundary so App and Link
# clients never need to understand the internal task state names.
WORK_STATE_MAP = {
    "approval": "waiting_approval",
    "ready": "queued",
    "running": "running",
    "completed": "completed",
    "canceled": "cancelled",
    "blocked": "waiting_input",
    "waiting": "waiting_input",
    "waiting_children": "running",
    "expired": "failed",
}


class A2APart(Model):
    """One A2A message or artifact part.

    A2A uses a discriminated part shape.  The nested file and data values are
    intentionally dictionaries because their exact fields are versioned by
    the A2A specification and by individual clients.
    """

    kind: Literal["text", "file", "data", "url"]
    text: str | None = None
    file: dict[str, Any] | None = None
    data: dict[str, Any] | None = None
    url: str | None = None
    metadata: dict[str, Any] | None = None

    @model_validator(mode="after")
    def one_value(self):
        values = {
            "text": self.text,
            "file": self.file,
            "data": self.data,
            "url": self.url,
        }
        if values[self.kind] is None:
            raise ValueError(f"{self.kind} part is missing its value")
        if sum(value is not None for value in values.values()) != 1:
            raise ValueError("an A2A part must contain exactly one value")
        if self.kind == "text" and not self.text.strip():
            raise ValueError("text part is empty")
        return self


class A2AMessage(Model):
    messageId: str = Field(min_length=1, max_length=256)
    role: Literal["user", "agent"]
    parts: list[A2APart] = Field(min_length=1, max_length=64)
    contextId: str | None = Field(default=None, max_length=256)
    taskId: str | None = Field(default=None, max_length=256)
    metadata: dict[str, Any] | None = None


class A2AStatus(Model):
    state: Literal[
        "submitted",
        "working",
        "input-required",
        "completed",
        "failed",
        "canceled",
        "rejected",
    ]
    message: A2AMessage | None = None
    timestamp: str | None = None


class A2AArtifact(Model):
    artifactId: str = Field(min_length=1, max_length=256)
    name: str | None = None
    parts: list[A2APart] = Field(min_length=1, max_length=64)
    metadata: dict[str, Any] | None = None


class A2ATask(Model):
    id: str = Field(min_length=1, max_length=256)
    contextId: str = Field(min_length=1, max_length=256)
    status: A2AStatus
    artifacts: list[A2AArtifact] | None = None
    history: list[A2AMessage] | None = None
    metadata: dict[str, Any] | None = None


class AgentCard(Model):
    """An internal capability description reserved for future interop."""

    name: str
    description: str
    url: str
    version: str
    protocolVersion: str = "1.0"
    capabilities: dict[str, bool]
    defaultInputModes: list[str]
    defaultOutputModes: list[str]
    skills: list[dict[str, Any]]
    metadata: dict[str, Any]


class Work(Model):
    """The Node's canonical timeline projection.

    This is the object shared by App, Node APIs and Link transport.  Link
    transport metadata stays outside the A2A Message and Task objects, while
    the user-facing timeline has one stable shape for chat, tasks and files.
    """

    id: str = Field(min_length=1, max_length=96)
    type: Literal[
        "message",
        "input_required",
        "artifact",
        "task",
        "progress",
        "result",
        "error",
        "cancelled",
    ]
    state: Literal[
        "queued",
        "received",
        "running",
        "waiting_input",
        "waiting_approval",
        "completed",
        "failed",
        "cancelled",
        "unknown",
        "approval",
        "ready",
        "waiting",
        "waiting_children",
        "expired",
    ]
    threadId: str = Field(min_length=1, max_length=96)
    taskId: str | None = None
    metadata: dict[str, Any] | None = None


def link_id(value: str | None, prefix: str) -> str:
    """Convert an external-style identifier into a safe Link identifier."""

    if isinstance(value, str) and _ID.fullmatch(value):
        return value
    source = value if isinstance(value, str) else ""
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()[:ID_HASH_LENGTH]
    return f"{prefix}-{digest}"


def message_text(message: A2AMessage) -> str:
    """Extract the textual prompt accepted by a Link local adapter."""

    text = "\n".join(part.text for part in message.parts if part.kind == "text" and part.text)
    if not text.strip():
        raise ValueError("Link Node currently accepts text A2A input")
    if len(text) > 8192:
        raise ValueError("A2A message exceeds the Link text limit")
    unsupported = [part.kind for part in message.parts if part.kind != "text"]
    if unsupported:
        raise ValueError("A2A file and data input must be uploaded as Link attachments first")
    return text


def _metadata(event: Event, **extra):
    value = {
        "link.nodeId": event.to.split("/", 1)[0],
        "link.agentId": event.to.split("/", 1)[1],
        "link.eventId": event.eventId,
        "link.threadId": event.threadId,
        "link.delivery": "local",
    }
    value.update(extra)
    return value


def event_to_message(event: Event, *, role: Literal["user", "agent"] | None = None) -> A2AMessage:
    """Project a Link event into a standard A2A Message."""

    parts = [A2APart(kind="text", text=event.text)]
    return A2AMessage(
        messageId=event.eventId,
        role=role or ("user" if event.kind in {"message", "question", "proposal", "evidence", "request_task"} else "agent"),
        parts=parts,
        contextId=event.threadId,
        taskId=event.caseId,
        metadata=_metadata(event, **{"link.kind": event.kind, "link.replyTo": event.replyTo}),
    )


def attachment_to_part(attachment: dict, *, url: str | None = None) -> A2APart:
    """Project Link attachment metadata into an A2A file part."""

    file = {
        "name": attachment["name"],
        "mimeType": attachment["mime"],
        "size": attachment["size"],
        "sha256": attachment["sha256"],
    }
    if url:
        file["uri"] = url
    return A2APart(kind="file", file=file, metadata={"link.attachmentId": attachment["id"]})


def event_artifact(event: Event, *, base_url: str | None = None) -> A2AArtifact | None:
    if not event.attachments:
        return None
    parts = []
    for attachment in event.attachments:
        data = attachment.model_dump()
        url = None
        if base_url:
            url = f"{base_url.rstrip('/')}/artifacts/{data['id']}"
        parts.append(attachment_to_part(data, url=url))
    return A2AArtifact(
        artifactId=f"artifact-{event.eventId}",
        name="Link attachments",
        parts=parts,
        metadata={"link.eventId": event.eventId, "link.threadId": event.threadId},
    )


def task_status(status: str, message: A2AMessage | None = None) -> A2AStatus:
    if status in {
        "submitted",
        "working",
        "input-required",
        "completed",
        "failed",
        "canceled",
        "rejected",
    }:
        return A2AStatus(state=status, message=message)
    return A2AStatus(state=A2A_STATES.get(status, "failed"), message=message)


def work_projection(event: Event, delivery: str, task_state: str | None = None):
    """Return the compact Work projection consumed by App and Web clients."""

    state = WORK_STATE_MAP.get(task_state, task_state) if task_state else None
    if state is None:
        state = {
            "queued": "queued",
            "delivered": "received",
            "received": "received",
            "rejected": "failed",
            "expired": "failed",
            "unknown": "unknown",
            "revoked": "failed",
        }.get(delivery, "received")
    if event.kind == "started":
        state = "running"
    elif event.kind == "result":
        state = "completed"
    elif event.kind in {"blocked", "question"}:
        state = "waiting_input"
    elif event.kind == "canceled":
        state = "cancelled"
    return Work(
        id=event.eventId,
        type=WORK_TYPES.get(event.kind, "message"),
        state=state,
        threadId=event.threadId,
        taskId=event.caseId,
    ).model_dump(exclude_none=False)


def task_from_store(
    task_id: str,
    context_id: str,
    status: str,
    *,
    event: Event | None = None,
    artifacts: list[A2AArtifact] | None = None,
    message: A2AMessage | None = None,
    history: list[A2AMessage] | None = None,
    metadata: dict[str, Any] | None = None,
) -> A2ATask:
    return A2ATask(
        id=task_id,
        contextId=context_id,
        status=task_status(status, message),
        artifacts=artifacts,
        history=history,
        metadata=metadata
        or ({"link.eventId": event.eventId, "link.caseId": event.caseId} if event else None),
    )


def status_event(task: A2ATask, event: Event | None = None) -> dict[str, Any]:
    """Return the SSE payload shape used by ``message/stream``."""

    status = task.status.model_dump(exclude_none=True)
    if event:
        status["message"] = event_to_message(event, role="agent").model_dump(exclude_none=True)
    return {"task": task.model_dump(exclude_none=True), "status": status}
