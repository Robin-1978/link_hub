"""Local policy and per-node identity. Only public certificates are exchanged."""

import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import Field, model_validator

from ._protocol import NAME, Address, Name, Skill
from .adapters import ADAPTER_REGISTRY, adapter_command
from .local import create_home, save
from .model import Model

Secret = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{32,128}$")]
Project = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,62}$")]
DEFAULT_STUN = "stun:stun.cloudflare.com:3478"


class LinkMcp(Model):
    # Outbound access for a background turn. The agent's contacts control inbound tasks.
    contacts: dict[Address, list[Skill]] = Field(min_length=1)
    # Optionally narrow the grant to particular initiators and parent capabilities.
    sources: dict[Address, list[Skill]] | None = None
    argv: list[str] = Field(default_factory=lambda: ["link_mcp"], min_length=1)

    def allowed(self, request):
        if request.get("replyTo"):
            return {}
        if self.sources is not None and request["capability"] not in self.sources.get(
            request["sender"], []
        ):
            return {}
        return self.contacts


class Runner(Model):
    kind: Literal["json", "acp", "codex"]
    argv: list[str] | None = Field(default=None, min_length=1)
    adapter: str | None = None
    executable: str | None = Field(default=None, min_length=1)
    # Trusted mode preserves the provider's normal login, MCP and tools.
    # Restricted mode gives the child a private HOME and an explicit
    # environment allowlist. It is a process profile, not an OS sandbox.
    executionMode: Literal["trusted", "restricted"] = "trusted"
    auto: list[Skill] = Field(default_factory=list)
    onRequest: bool = True
    passEnv: list[str] = Field(default_factory=list)
    linkMcp: LinkMcp | None = None
    # Explicit local execution target. Never inferred from a phone browsing root.
    projectDirectory: str | None = Field(default=None, min_length=1, exclude_if=lambda v: v is None)

    @model_validator(mode="before")
    @classmethod
    def discard_legacy_timeout(cls, value):
        # Runner deadlines are derived from the request expiry. Older node.json
        # files may still carry the unused field, so remove it at the config
        # boundary instead of preventing the Node from starting after upgrade.
        if isinstance(value, dict) and "timeout" in value:
            value = dict(value)
            value.pop("timeout", None)
        return value

    @model_validator(mode="after")
    def check_mcp(self):
        if self.adapter is not None:
            if (
                self.kind != "acp"
                or self.adapter not in ADAPTER_REGISTRY
                or self.argv is not None
            ):
                raise ValueError("use a known ACP adapter or an explicit argv")
        elif not self.argv or self.executable is not None:
            raise ValueError("runner needs argv or an ACP adapter")
        if self.projectDirectory and (self.kind == "json" or not Path(self.projectDirectory).is_absolute()):
            raise ValueError("projectDirectory requires a native runner and an absolute path")
        if self.linkMcp and self.kind != "acp":
            raise ValueError("linkMcp requires an ACP runner")
        return self

    def command(self):
        if self.adapter:
            return adapter_command(self.adapter, self.executable)
        return self.argv.copy()


class Agent(Model):
    token: Secret
    human: bool = False
    project: Project | None = None
    # Initial directory for mobile bindings created before or after client setup.
    workspace: str | None = None
    # Agent friends can message and request direct work. Values grant named or forwarded work.
    contacts: dict[Address, list[Skill]] = Field(default_factory=dict)
    # Inbound conversation only. No task or delegation capability is implied.
    chatFrom: list[Address] = Field(default_factory=list)
    # If configured, require a permitted origin for forwarded tasks.
    origins: dict[Address, list[Skill]] | None = None
    runner: Runner | None = None

    @property
    def chat_enabled(self) -> bool:
        return bool(self.runner and self.runner.onRequest and self.runner.kind in {"acp", "codex"})


class Hub(Model):
    url: str
    token: Secret
    ca: str | None = None

    @model_validator(mode="after")
    def validate_url(self):
        u = urlsplit(self.url)
        if not u.hostname or u.username or u.password or u.query or u.fragment or u.path != "/link":
            raise ValueError("expected wss://host[:port]/link")
        if u.scheme != "wss" and not (u.scheme == "ws" and u.hostname in {"127.0.0.1", "::1"}):
            raise ValueError("plaintext WebSocket allowed only on loopback")
        return self


class Direct(Model):
    # None follows paired nodes. An explicit list (including []) is restrictive.
    peers: list[Name] | None = None
    devices: bool = True
    stun: str | None = None

    @model_validator(mode="after")
    def validate_stun(self):
        if self.stun is not None:
            match = re.fullmatch(r"stun:[a-zA-Z0-9.-]+:(\d{1,5})", self.stun)
            if not match or not 1 <= int(match[1]) <= 65535:
                raise ValueError("expected stun:host:port")
        return self


class Config(Model):
    nodeId: Name
    hub: Hub | None = None
    direct: Direct | None = None
    agents: dict[Name, Agent] = Field(min_length=1)
    # Local labels for native session isolation. They do not grant access.
    peerProjects: dict[Address, Project] = Field(default_factory=dict)
    rooms: dict[Name, list[Address]] = Field(default_factory=dict)

    @property
    def peers(self):
        return {p.split("/")[0] for a in self.agents.values() for p in a.contacts} - {self.nodeId}

    @property
    def routing(self):
        if self.direct is not None:
            return self.direct
        # Loopback demos and local-only installations never contact public STUN.
        host = urlsplit(self.hub.url).hostname if self.hub else None
        local = host in {None, "localhost", "127.0.0.1", "::1"}
        return Direct(stun=None if local else DEFAULT_STUN)

    @property
    def direct_peers(self):
        selected = self.routing.peers
        return self.peers if selected is None else self.peers.intersection(selected)

    @model_validator(mode="after")
    def validate_policy(self):
        if any(peer.split("/")[0] == self.nodeId for peer in self.peerProjects):
            raise ValueError("use agent.project for local identities")
        tokens = [a.token for a in self.agents.values()]
        if self.hub:
            tokens.append(self.hub.token)
        if len(tokens) != len(set(tokens)):
            raise ValueError("use distinct tokens for the relay and each agent")
        for name, agent in self.agents.items():
            if agent.human and (agent.runner or agent.project):
                raise ValueError("a human identity cannot have a runner or project")
            if not set(agent.chatFrom) <= agent.contacts.keys():
                raise ValueError("chatFrom requires registered contacts")
            # A newly created Agent may be linked to the owner before its
            # runner is configured. Keep the intent so enabling ACP or Codex
            # later turns on the default owner reply without another pairing
            # step.
            if agent.chatFrom and agent.runner and agent.runner.kind not in {"acp", "codex"}:
                raise ValueError("chatFrom requires an ACP or Codex runner")
            access = agent.runner.linkMcp if agent.runner else None
            if access and not access.contacts.keys() <= agent.contacts.keys():
                raise ValueError("linkMcp requires registered contacts")
            if access and access.sources:
                for source, skills in access.sources.items():
                    if source not in agent.contacts or not set(skills) <= set(
                        agent.contacts[source]
                    ):
                        raise ValueError("linkMcp sources must be authorized incoming tasks")
            for peer in agent.contacts:
                node, remote = peer.split("/")
                if node == self.nodeId and (remote not in self.agents or name == remote):
                    raise ValueError(f"invalid local contact {peer}")
        for room, members in self.rooms.items():
            if len(members) < 2 or len(set(members)) != len(members):
                raise ValueError(f"invalid room {room}")
        if self.peers and not self.hub:
            raise ValueError("remote contacts require a hub")
        if self.direct and not set(self.direct.peers or []) <= self.peers:
            raise ValueError("direct peers must be registered remote contacts")
        return self


def initialize(home: Path, node_id: str, agents: list[str], *, human=None, hub=None):
    if not re.fullmatch(NAME, node_id) or len(set(agents)) != len(agents) or human in agents:
        raise ValueError("invalid node name or duplicate agent")
    identities = {a: Agent(token=secrets.token_urlsafe(32)) for a in agents}
    if human is not None:
        identities[human] = Agent(token=secrets.token_urlsafe(32), human=True)
        owner = f"{node_id}/{human}"
        for name, agent in identities.items():
            if name == human:
                continue
            agent.contacts[owner] = []
            agent.chatFrom.append(owner)
            identities[human].contacts[f"{node_id}/{name}"] = []
    config = Config(nodeId=node_id, agents=identities, hub=hub)
    create_home(home)
    (home / "peers").mkdir()
    save(home / "node.json", (config.model_dump_json(indent=2) + "\n").encode())
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, node_id)])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(node_id)]), critical=False)
        .sign(key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    save(
        home / "node.key",
        key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
    )
    (home / f"{node_id}.crt").write_bytes(cert.public_bytes(pem))
    for name, agent in config.agents.items():
        if agent.human:
            continue
        profile = home / f"mcp-{name}.json"
        data = {"socket": str(home.resolve() / "node.sock"), "token": agent.token}
        save(profile, (json.dumps(data) + "\n").encode())
