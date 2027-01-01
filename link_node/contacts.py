"""Apply console policy changes without replacing the live Store or any running worker."""

import json
import secrets
from datetime import datetime, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

from .config import Agent, Config
from .events import Event
from .local import save
from .sessions import prune_sessions


def checked_pin(node, peer, pem):
    """Only the certificate of this exact node may be pinned. Never replace a pin."""
    cert = x509.load_pem_x509_certificate(pem.encode("ascii"))
    cert.verify_directly_issued_by(cert)
    if not cert.not_valid_before_utc <= datetime.now(timezone.utc) < cert.not_valid_after_utc:
        raise ValueError("对方证书已过期或尚未生效")
    names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    if names.get_values_for_type(x509.DNSName) != [peer]:
        raise ValueError("证书与节点名称不匹配")
    target = node.home / "peers" / f"{peer}.crt"
    if target.exists() and x509.load_pem_x509_certificate(target.read_bytes()) != cert:
        raise ValueError("对方证书与本机记录不符，请线下核验")
    return target, cert


def fingerprint(cert):
    return cert.fingerprint(hashes.SHA256()).hex(":")


def editable(node):
    path = node.home / "node.json"
    if Config.model_validate_json(path.read_bytes()) != node.cfg:
        raise ValueError("磁盘配置已更改，请重启节点后再操作")
    return path, node.cfg.model_copy(deep=True)


def add_identity(node, name, human):
    path, change = editable(node)
    profile = node.home / f"mcp-{name}.json"
    if name in change.agents or profile.exists():
        raise ValueError("身份名称已存在")
    agent = Agent(token=secrets.token_urlsafe(32), human=human)
    change.agents[name] = agent
    # A Node's human owner is an internal local peer of every hosted Agent.
    # Keep this relationship out of the pairing flow.  It is needed for an
    # Agent to return a file, question or ordinary reply to the owner.
    owner = next((n for n, item in change.agents.items() if item.human), None)
    if not human and owner:
        owner_address = f"{change.nodeId}/{owner}"
        agent.contacts[owner_address] = []
        agent.chatFrom.append(owner_address)
        change.agents[owner].contacts[f"{change.nodeId}/{name}"] = []
    elif human and owner == name:
        for other, item in change.agents.items():
            if other == name or item.human:
                continue
            agent.contacts[f"{change.nodeId}/{other}"] = []
            item.contacts[f"{change.nodeId}/{name}"] = []
            item.chatFrom.append(f"{change.nodeId}/{name}")
    change = Config.model_validate(change.model_dump())
    if not human:
        data = {"socket": str(node.home.resolve() / "node.sock"), "token": agent.token}
        save(profile, (json.dumps(data) + "\n").encode())
    try:
        save(path, (change.model_dump_json(indent=2) + "\n").encode())
    except OSError:
        if not human:
            profile.unlink(missing_ok=True)
        raise
    node.cfg.agents[name] = agent
    if not human and owner:
        node.cfg.agents[owner].contacts[f"{node.cfg.nodeId}/{name}"] = []
    elif human and owner == name:
        for other, item in node.cfg.agents.items():
            if other != name and not item.human:
                item.contacts[f"{node.cfg.nodeId}/{name}"] = []
                item.chatFrom.append(f"{node.cfg.nodeId}/{name}")


def ensure_owner_contacts(node):
    """Repair the mandatory local owner links left by older Node versions.

    The owner is deliberately an internal identity and stays hidden from the
    App's Agent cards.  Its protocol address still has to be present in both
    directions so a newly added Agent can send messages and attachments to
    the administrator without a separate pairing step.
    """

    cfg = node.cfg
    owner = next((n for n, item in cfg.agents.items() if item.human), None)
    if owner is None:
        return False
    owner_address = f"{cfg.nodeId}/{owner}"
    owner_agent = cfg.agents[owner]
    changed = False
    for name, agent in cfg.agents.items():
        if name == owner or agent.human:
            continue
        agent_address = f"{cfg.nodeId}/{name}"
        if owner_address not in agent.contacts:
            agent.contacts[owner_address] = []
            if owner_address not in agent.chatFrom:
                agent.chatFrom.append(owner_address)
            changed = True
        if agent_address not in owner_agent.contacts:
            owner_agent.contacts[agent_address] = []
            changed = True
    if not changed:
        return False
    path = node.home / "node.json"
    updated = Config.model_validate(cfg.model_dump())
    save(path, (updated.model_dump_json(indent=2) + "\n").encode())
    node.cfg = updated
    return True


def add_contact(agent, address):
    if address not in agent.contacts:
        agent.contacts[address] = []
        if agent.chat_enabled:
            agent.chatFrom.append(address)


def connect_local(node, name, other):
    path, change = editable(node)
    if name == other or other not in change.agents:
        raise ValueError("请选择其他本机身份")
    for source, target in [(name, other), (other, name)]:
        add_contact(change.agents[source], f"{change.nodeId}/{target}")
    save(path, (change.model_dump_json(indent=2) + "\n").encode())
    for local in [name, other]:
        node.cfg.agents[local].contacts = change.agents[local].contacts
        node.cfg.agents[local].chatFrom = change.agents[local].chatFrom


def cancel_revoked(node, name, peer):
    owner = f"{node.cfg.nodeId}/{name}"
    rows = node.store.db.execute(
        """SELECT id,version,request FROM tasks WHERE owner=? AND json_extract(request,'$.sender')=?
           AND status NOT IN ('completed','canceled','expired')""",
        (owner, peer),
    ).fetchall()
    for key, version, request in rows:
        try:
            node.store.authorize(Event.model_validate_json(request), True)
        except ValueError:
            node.store.cancel(owner, key, version, notify_optional=True)
            if job := node.running.get(key):
                job.cancel()


def update(node, name, address, allowed, *, certificate=None, auto_reply=None):
    cfg = node.cfg
    peer, other = address.split("/")
    contact = cfg.agents[name].contacts
    path, change = editable(node)
    if certificate is None:
        if address not in contact:
            raise ValueError("未知联系人")
    else:
        if peer == cfg.nodeId:
            raise ValueError("不能与本节点配对")
        target, cert = checked_pin(node, peer, certificate)
        allowed = contact.get(address, [])  # Re-pairing must not change capability grants.
    agent = change.agents[name]
    if certificate is not None:
        add_contact(agent, address)
    changes = [(name, address)]
    if auto_reply is not None:
        if allowed is None or certificate is not None or not agent.chat_enabled:
            raise ValueError("请先配置可自动应答的 ACP 或 Codex 运行器")
        if auto_reply and address not in agent.chatFrom:
            agent.chatFrom.append(address)
        elif not auto_reply:
            agent.chatFrom = [p for p in agent.chatFrom if p != address]
    if allowed is None:
        if peer == cfg.nodeId and (
            cfg.agents[other].human or cfg.agents[name].human
        ):
            raise ValueError("本机 owner 联系人不能移除")
        if peer == cfg.nodeId:
            changes.append((other, f"{peer}/{name}"))
        for owner, source in changes:
            target_agent = change.agents[owner]
            target_agent.contacts.pop(source, None)
            target_agent.chatFrom = [p for p in target_agent.chatFrom if p != source]
            access = target_agent.runner and target_agent.runner.linkMcp
            if access:
                access.contacts.pop(source, None)
                if access.sources is not None:
                    access.sources.pop(source, None)
                if not access.contacts:
                    target_agent.runner.linkMcp = None
        if change.direct and change.direct.peers is not None and peer not in change.peers:
            # An empty allowlist must stay empty when the last peer is removed.
            change.direct.peers = [p for p in change.direct.peers if p != peer]
    else:
        agent.contacts[address] = allowed
    # Revalidate runner dependencies, addresses, and capability names before writing.
    change = Config.model_validate(change.model_dump())
    if certificate is not None and not target.exists():
        save(target, cert.public_bytes(serialization.Encoding.PEM))
    save(path, (change.model_dump_json(indent=2) + "\n").encode())
    for owner, _ in changes:
        current, updated = cfg.agents[owner], change.agents[owner]
        current.contacts, current.chatFrom = updated.contacts, updated.chatFrom
        if current.runner:
            current.runner.linkMcp = updated.runner.linkMcp
    node.store.changed.set()
    cfg.direct = change.direct
    # Revocation also invalidates a pending or in-flight turn, even if the
    # contact is immediately allowed again before its process exits.
    with node.store.db as db:
        for owner, source in changes:
            if allowed is None or not set(contact.get(address, [])).issubset(allowed):
                cancel_revoked(node, owner, source)
            if source not in cfg.agents[owner].chatFrom:
                db.execute(
                    "UPDATE events SET chat=NULL WHERE owner=? AND peer=? AND chat IS NOT NULL",
                    (f"{cfg.nodeId}/{owner}", source),
                )
    prune_sessions(node.store.db, cfg, node.home)
    if allowed is None:
        node.store.prune_paths()
        with node.store.db as db:
            for row in db.execute("SELECT * FROM events WHERE state='queued'").fetchall():
                node.store._eligible(row)
    node.sync_links()
