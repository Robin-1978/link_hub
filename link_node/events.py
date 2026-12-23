"""Application events. Neither the hub nor the tool bridge sees the transport protocol."""

import time
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, model_validator

from .config import Address, Model, Name, Skill

ID = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}$")]
Text = Annotated[str, Field(min_length=1, max_length=8192)]
Kind = Literal[
    "message",
    "question",
    "evidence",
    "proposal",
    "request_task",
    "started",
    "result",
    "blocked",
    "canceled",
]


def new_id():
    return uuid4().hex


class Event(Model):
    eventId: ID = Field(default_factory=new_id)
    threadId: ID = Field(default_factory=new_id)
    caseId: ID | None = None
    sender: Address
    to: Address
    kind: Kind
    text: Text
    replyTo: ID | None = None
    origin: Address | None = None
    capability: Skill | None = None
    room: Name | None = None
    createdAt: int = Field(default_factory=lambda: int(time.time()), ge=0)
    expiresAt: int | None = None

    @model_validator(mode="after")
    def consistent(self):
        if self.origin and (not self.replyTo or self.kind != "request_task"):
            raise ValueError("origin is only valid on a delegated task")
        if not self.text.strip() or self.sender == self.to:
            raise ValueError("invalid text or recipient")
        if self.kind == "request_task":
            if not self.capability or not self.expiresAt or self.room or not self.caseId:
                raise ValueError("tasks need a case, a capability, a deadline and one recipient")
            if not 0 < self.expiresAt - self.createdAt <= 604800:
                raise ValueError("task lifetime must be between 1 second and 7 days")
        elif self.capability is not None or self.expiresAt is not None:
            raise ValueError("unexpected task fields")
        if self.kind in {"started", "result", "blocked", "canceled"} and not self.replyTo:
            raise ValueError("missing original task")
        return self
