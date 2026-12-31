"""Application events. Neither the hub nor the tool bridge sees the transport protocol."""

import time
from uuid import uuid4

from pydantic import Field, model_validator

from ._protocol import ID, Address, Kind, Name, ResponsePolicy, Skill, Text
from .model import Model


def new_id():
    return uuid4().hex


def work_options(work, response_policy):
    """The same send contract applies to foreground and task-scoped MCP."""
    if response_policy not in {"required", "optional", "none"}:
        raise ValueError("invalid response policy")
    if work is None:
        return None, 3600
    if not isinstance(work, dict) or set(work) - {"capability", "ttl"}:
        raise ValueError("work must contain only capability and ttl")
    if response_policy != "required":
        raise ValueError("work responses are always required")
    capability = work.get("capability", "project")
    ttl = work.get("ttl", 3600)
    if (
        not isinstance(capability, str)
        or not capability
        or type(ttl) is not int
        or not 1 <= ttl <= 604800
    ):
        raise ValueError("invalid work description")
    return capability, ttl


class Attachment(Model):
    id: ID
    name: str = Field(min_length=1, max_length=255, pattern=r"^[^\x00/\\]+$")
    mime: str = Field(
        min_length=1,
        max_length=127,
        pattern=r"^[a-zA-Z0-9][a-zA-Z0-9!#$&^_.+-]*/[a-zA-Z0-9][a-zA-Z0-9!#$&^_.+-]*$",
    )
    size: int = Field(ge=1, le=32 * 1024 * 1024)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Event(Model):
    eventId: ID = Field(default_factory=new_id)
    threadId: ID = Field(default_factory=new_id)
    caseId: ID | None = None
    sender: Address
    to: Address
    kind: Kind
    text: Text
    # Keep the default wire-compatible with existing events. Non-default
    # policies are serialized explicitly and old events validate as required.
    responsePolicy: ResponsePolicy = Field(
        default="required", exclude_if=lambda value: value == "required"
    )
    replyTo: ID | None = None
    origin: Address | None = None
    capability: Skill | None = None
    room: Name | None = None
    createdAt: int = Field(default_factory=lambda: int(time.time()), ge=0)
    expiresAt: int | None = None
    attachments: list[Attachment] | None = None
    verification: str | None = Field(default=None, max_length=1024, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def consistent(self):
        if self.verification is not None and (self.kind != "result" or not self.verification.strip()):
            raise ValueError("verification requires a result and non-empty evidence")
        if self.origin and (not self.replyTo or self.kind != "request_task"):
            raise ValueError("origin is only valid on a delegated task")
        if not self.text.strip() or self.sender == self.to:
            raise ValueError("invalid text or recipient")
        if self.attachments:
            if self.kind not in {"message", "question", "evidence", "proposal", "request_task"}:
                raise ValueError("attachments are only valid on user events")
            if len(self.attachments) > 8:
                raise ValueError("too many attachments")
        if (
            self.kind not in {"message", "question", "evidence", "proposal", "request_task"}
            and self.responsePolicy != "required"
        ):
            raise ValueError("response policy is only valid on user events")
        if self.kind == "request_task" and self.responsePolicy != "required":
            raise ValueError("tasks require a result")
        if self.kind == "request_task":
            if not self.capability or not self.expiresAt or self.room or not self.caseId:
                raise ValueError("tasks need a case, a capability, a deadline and one recipient")
            if not 0 < self.expiresAt - self.createdAt <= 604800:
                raise ValueError("task lifetime must be between 1 second and 7 days")
        elif self.capability is not None or self.expiresAt is not None:
            raise ValueError("unexpected task fields")
        if (
            self.kind
            in {"waiting_approval", "ready", "started", "skipped", "result", "blocked", "canceled"}
            and not self.replyTo
        ):
            raise ValueError("missing original request")
        return self
