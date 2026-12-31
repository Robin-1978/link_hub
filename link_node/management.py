"""Node management shared by the local console, CLI and approved admin devices."""

import asyncio
from functools import cached_property
from typing import Literal

from cryptography import x509
from pydantic import Field
from websockets.exceptions import WebSocketException

from . import development
from ._protocol import ID, Address, Name, Skill, Text
from .contacts import add_identity, connect_local, fingerprint, update
from .model import Model
from .pairing import Pairing
from .version import NODE_VERSION


class Actor(Model):
    name: Name


class NewIdentity(Model):
    name: Name
    human: bool


class ConnectClient(Actor):
    client: Literal["codex", "opencode", "claude", "pi"]
    workspace: str | None = None


class BindProject(Actor):
    directory: str | None


class Local(Actor):
    other: Name


class Join(Actor):
    code: str = Field(min_length=1, max_length=200)


class JoinHub(Model):
    link: str = Field(min_length=1, max_length=2048)


class RequestContact(Actor):
    target: str = Field(min_length=1, max_length=127)
    note: str = Field(default="", max_length=100, pattern=r"^[^\p{C}]*$")


class Decision(Model):
    id: str
    action: Literal["approve", "reject", "cancel"]


class PairDecision(Decision):
    name: Name | None = None


class Contact(Actor):
    address: Address
    allowed: list[Skill] | None
    autoReply: bool | None = None


class Content(Model):
    to: str
    text: Text
    capability: Skill | None = None
    work: dict | None = None
    responsePolicy: Literal["required", "optional", "none"] = "required"
    threadId: ID | None = None
    caseId: ID | None = None
    replyTo: ID | None = None
    attachments: list[dict] | None = None


class Message(Content, Actor):
    pass


class DeviceInvite(Actor):
    writable: bool = False


class Revoke(Model):
    id: ID


class Development(Model):
    device: ID | None = None
    workspace: str | None = None


class Collaboration(Model):
    id: ID
    action: Literal["approve", "reject", "revoke"]


class ClearConversation(Actor):
    peer: Address
    threadId: ID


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

    def identity(self, name, *, states=None):
        cfg = self.node.cfg
        agent = cfg.agents[name]
        info = self.node.operate(name, "list_peers", {})
        for peer in info["peers"]:
            address = peer["address"]
            node_id, target = address.split("/")
            if node_id == cfg.nodeId and cfg.agents[target].human:
                # The local owner is a required protocol route, not a
                # user-facing contact.  Keep the marker so App and console
                # views can hide it while MCP still sees the exact address.
                peer["internal"] = True
            if agent.chat_enabled:
                peer["autoReply"] = address in agent.chatFrom
            if node_id == cfg.nodeId and not cfg.agents[target].human:
                local = cfg.agents[target]
                peer["chatActive"] = local.chat_enabled and info["self"] in local.chatFrom
        info.update(
            name=name,
            human=agent.human,
            runner=agent.runner.kind if agent.runner else None,
            automatic=bool(agent.runner and agent.runner.onRequest),
            executionMode=agent.runner.executionMode if agent.runner else None,
            state=(states or self.node.node_status(name)["agents"])[name]["state"],
        )
        return info

    def messages(self, name, peer, limit=50):
        return self.history(name, peer, limit)["events"]

    def threads(self, name, peer, limit=25, before=None):
        return self.node.store.threads(f"{self.node.cfg.nodeId}/{name}", peer, limit, before)

    def history(self, name, peer, limit, before=None, thread_id=None, *, sync=False, after=None):
        cfg = self.node.cfg
        owner = f"{cfg.nodeId}/{name}"
        if peer not in cfg.agents[name].contacts and not (
            peer.startswith("#") and owner in cfg.rooms.get(peer[1:], [])
        ):
            raise ValueError("未知联系人")
        if sync:
            return self.node.store.device_changes(owner, peer, limit, after)
        return self.node.store.history(owner, peer, limit, before, thread_id)

    def send(self, name, data, client_key=None):
        params = data.model_dump(include=set(Content.model_fields), exclude_none=True)
        if client_key is not None:
            params["clientRequestId"] = client_key
        if data.capability and getattr(data, "work", None) is None:
            params["work"] = {"capability": data.capability}
            params.pop("capability", None)
        return self.node.operate(name, "send", params)

    def owner_snapshot(self, name=None, peer=None, thread_id=None):
        node = self.node
        cfg = node.cfg
        states = node.node_status()["agents"]
        identities = [self.identity(user, states=states) for user in cfg.agents]
        response = {
            "nodeId": cfg.nodeId,
            "version": NODE_VERSION,
            "fingerprint": self.fingerprint,
            "hub": cfg.hub.url if cfg.hub else None,
            "membership": node.membership.state,
            "stun": cfg.routing.stun,
            "identities": identities,
            "pairing": self.pairing.state,
            "devices": node.devices.state(),
            "collaborations": node.store.collaborations.list(),
            "attachments": node.store.attachments.stats(),
        }
        for identity in identities:
            agent = cfg.agents[identity["name"]]
            if agent.runner and agent.runner.projectDirectory:
                identity["projectDirectory"] = agent.runner.projectDirectory
            if kind := development.provider(agent):
                identity["client"] = kind
                identity["installed"] = bool(development.native_client(kind, agent.runner))
        for binding in response["devices"]["bindings"]:
            sources = development.sources(node.store.db, binding["id"])
            binding["development"] = [item["provider"] for item in sources]
            binding["workspace"] = bool(sources) and all(s.get("workspace") for s in sources)
        if name and peer and name in cfg.agents:
            try:
                if not peer.startswith("#"):
                    latest = self.messages(name, peer, limit=1)
                    response["latestThreadId"] = latest[0]["threadId"] if latest else None
                    thread_id = thread_id or response["latestThreadId"]
                response["messages"] = self.history(name, peer, 50, thread_id=thread_id)["events"]
                response["threadId"] = thread_id
            except ValueError:
                pass  # The console may still have a removed contact selected.
        return response

    def app_invite(self):
        """Use a personal inbox for chat, including on an Agent-only installation."""
        cfg = self.node.cfg
        if not cfg.hub:
            raise ValueError("请先加入 Hub")
        name = next((n for n, a in cfg.agents.items() if a.human), None)
        if not name:
            name = "owner"
            index = 1
            while name in cfg.agents or (self.node.home / f"mcp-{name}.json").exists():
                index += 1
                name = f"owner-{index}"
            add_identity(self.node, name, True)
            self.revision += 1
        return self.node.devices.invite(name, True, admin=True)

    async def local_action(self, operation, payload):
        if operation == "doctor":
            from .onboarding import diagnostics

            Model.model_validate_json(payload)
            return diagnostics(self.node)
        if operation == "status":
            Model.model_validate_json(payload)
            status = self.node.node_status()
            providers = {name: kind for kind, name in development.agents(self.node.cfg).items()}
            for name, item in status["agents"].items():
                item["client"] = providers.get(name)
            return status
        if operation == "bind-project":
            data = BindProject.model_validate_json(payload)
            development.bind_project(self.node, data.name, data.directory)
            self.revision += 1
            return {"bound": bool(data.directory)}
        if operation == "connect-client":
            data = ConnectClient.model_validate_json(payload)
            development.connect_client(self.node, data.name, data.client, data.workspace)
            self.node.start_worker(data.name)
            self.revision += 1
            return {"client": data.client}
        try:
            if operation == "join-hub":
                data = JoinHub.model_validate_json(payload)
                return await self.node.membership.join(data.link)
            if operation == "invite-node":
                Model.model_validate_json(payload)
                return await self.node.membership.invite()
        except (WebSocketException, OSError, asyncio.TimeoutError):
            raise ValueError("请检查 Hub 地址、入网授权、节点重名或链接是否已过期") from None
        return self.owner_action(operation, payload)

    def owner_action(self, operation, payload):
        node = self.node
        model = {
            "app-invite": Model,
            "app-status": Model,
            "device-invite": DeviceInvite,
            "device-decision": Decision,
            "device-revoke": Revoke,
            "enable-development": Development,
            "disable-development": Development,
            "identity": NewIdentity,
            "local": Local,
            "invite": Actor,
            "join": Join,
            "request": RequestContact,
            "decision": PairDecision,
            "contact": Contact,
            "collaboration": Collaboration,
            "send": Message,
            "task": Task,
            "attachments-clear": Model,
            "conversation-clear": ClearConversation,
        }.get(operation)
        if model is None:
            raise LookupError("unknown operation")
        data = model.model_validate_json(payload)
        if isinstance(data, Actor) and data.name not in node.cfg.agents:
            raise ValueError("未知本机身份")
        if operation == "app-invite":
            return self.app_invite()
        if operation == "app-status":
            return node.devices.state()
        if operation == "attachments-clear":
            return node.store.attachments.purge_local()
        if operation == "conversation-clear":
            result = node.store.clear_thread(
                f"{node.cfg.nodeId}/{data.name}", data.peer, data.threadId
            )
            self.revision += 1
            return result
        if operation in {"enable-development", "disable-development"}:
            configured = development.configure(
                node, data.device, operation == "enable-development", data.workspace
            )
            self.revision += 1
            return configured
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
        elif operation == "request":
            self.pairing.request(data.name, data.target.strip(), data.note)
        elif operation == "decision":
            self.pairing.decide(data.id, data.action, data.name)
        elif operation == "collaboration":
            for task in node.store.collaborations.decide(data.id, data.action):
                if task in node.running:
                    node.running[task].cancel()
            self.revision += 1
        elif operation == "contact":
            update(node, data.name, data.address, data.allowed, auto_reply=data.autoReply)
            self.revision += 1
        elif operation == "send":
            return self.send(data.name, data)
        elif operation == "task":
            owner = f"{node.cfg.nodeId}/{data.name}"
            if data.action == "cancel":
                node.store.cancel(owner, data.taskId, data.version)
                if job := node.running.get(data.taskId):
                    job.cancel()
            else:
                if not data.text or not data.text.strip():
                    raise ValueError("请填写任务结果")
                claimed = node.store.claim(owner, data.taskId, data.version)
                node.store.finish(owner, data.taskId, claimed["claim"], data.text)
        return {"ok": True}
