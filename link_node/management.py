"""Local management operations. Devices only use methods scoped to their bound user."""

from functools import cached_property
from typing import Literal

from cryptography import x509
from pydantic import Field

from ._protocol import ID, Address, Name, Skill, Text
from .contacts import add_identity, connect_local, fingerprint, update
from .model import Model
from .pairing import Pairing


class Actor(Model):
    name: Name


class NewIdentity(Model):
    name: Name
    human: bool


class Local(Actor):
    other: Name


class Join(Actor):
    code: str = Field(min_length=1, max_length=200)


class Decision(Model):
    id: str
    action: Literal["approve", "reject", "cancel"]


class Contact(Actor):
    address: Address
    allowed: list[Skill] | None


class Content(Model):
    to: str
    text: Text
    capability: Skill | None = None
    threadId: ID | None = None
    caseId: ID | None = None
    replyTo: ID | None = None


class Message(Content, Actor):
    pass


class DeviceInvite(Actor):
    writable: bool = False


class Revoke(Model):
    id: ID


class Task(Actor):
    taskId: ID
    version: int
    action: Literal["complete", "cancel"]
    text: Text | None = None


class Management:
    def __init__(self, node):
        self.node = node
        self.pairing = Pairing(node)
        self.revision = 0

    @cached_property
    def fingerprint(self):
        node = self.node
        return fingerprint(
            x509.load_pem_x509_certificate((node.home / f"{node.cfg.nodeId}.crt").read_bytes())
        )

    def identity(self, name):
        agent = self.node.cfg.agents[name]
        info = self.node.operate(name, "list_peers", {})
        info.update(
            name=name,
            human=agent.human,
            runner=agent.runner.kind if agent.runner else None,
            automatic=bool(agent.runner and agent.runner.onRequest),
        )
        return info

    def messages(self, name, peer, limit=50):
        return self.history(name, peer, limit)["events"]

    def history(self, name, peer, limit, before=None):
        cfg = self.node.cfg
        owner = f"{cfg.nodeId}/{name}"
        if peer not in cfg.agents[name].contacts and not (
            peer.startswith("#") and owner in cfg.rooms.get(peer[1:], [])
        ):
            raise ValueError("未知联系人")
        return self.node.store.history(owner, peer, limit, before)

    def send(self, name, data, client_key=None):
        params = data.model_dump(include=set(Content.model_fields), exclude_none=True)
        if client_key is not None:
            params["clientRequestId"] = client_key
        method = "request_task" if data.capability else "send_message"
        return self.node.operate(name, method, params)

    def owner_snapshot(self, name=None, peer=None):
        node = self.node
        cfg = node.cfg
        identities = [self.identity(user) for user in cfg.agents]
        response = {
            "nodeId": cfg.nodeId,
            "fingerprint": self.fingerprint,
            "hub": cfg.hub.url if cfg.hub else None,
            "stun": cfg.direct.stun if cfg.direct else None,
            "identities": identities,
            "pairing": self.pairing.state,
            "devices": node.devices.state(),
        }
        if name and peer and name in cfg.agents:
            try:
                response["messages"] = self.messages(name, peer)
            except ValueError:
                pass  # The console may still have a removed contact selected.
        return response

    def owner_action(self, operation, payload):
        node = self.node
        model = {
            "device-invite": DeviceInvite,
            "device-decision": Decision,
            "device-revoke": Revoke,
            "identity": NewIdentity,
            "local": Local,
            "invite": Actor,
            "join": Join,
            "decision": Decision,
            "contact": Contact,
            "send": Message,
            "task": Task,
        }.get(operation)
        if model is None:
            raise LookupError("unknown operation")
        data = model.model_validate_json(payload)
        if isinstance(data, Actor) and data.name not in node.cfg.agents:
            raise ValueError("未知本机身份")
        if operation == "device-invite":
            return node.devices.invite(data.name, data.writable)
        if operation == "device-decision":
            node.devices.decide(data.id, data.action)
        elif operation == "device-revoke":
            node.devices.revoke(data.id)
        elif operation == "identity":
            add_identity(node, data.name, data.human)
            self.revision += 1
        elif operation == "local":
            connect_local(node, data.name, data.other)
            self.revision += 1
        elif operation == "invite":
            self.pairing.start(data.name)
        elif operation == "join":
            self.pairing.start(data.name, data.code.strip())
        elif operation == "decision":
            self.pairing.decide(data.id, data.action)
        elif operation == "contact":
            update(node, data.name, data.address, data.allowed)
            self.revision += 1
        elif operation == "send":
            return self.send(data.name, data)
        elif operation == "task":
            params = {"taskId": data.taskId, "expectedVersion": data.version}
            if data.action == "cancel":
                node.operate(data.name, "cancel_task", params)
            else:
                if not data.text or not data.text.strip():
                    raise ValueError("请填写任务结果")
                claimed = node.operate(data.name, "claim_task", params)
                node.operate(
                    data.name,
                    "submit_result",
                    {
                        "taskId": data.taskId,
                        "claim": claimed["claim"],
                        "text": data.text,
                    },
                )
        return {"ok": True}
