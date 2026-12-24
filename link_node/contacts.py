"""Apply console policy changes without replacing the live Store or any running worker."""

import json
import os
import secrets
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

from .config import Agent, Config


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


def save(path: Path, data: bytes):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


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


def connect_local(node, name, other):
    path, change = editable(node)
    if name == other or other not in change.agents:
        raise ValueError("请选择其他本机身份")
    for source, target in [(name, other), (other, name)]:
        change.agents[source].contacts.setdefault(f"{change.nodeId}/{target}", [])
    save(path, (change.model_dump_json(indent=2) + "\n").encode())
    for local in [name, other]:
        node.cfg.agents[local].contacts = change.agents[local].contacts


def ensure_idle(node, name, address):
    owner = f"{node.cfg.nodeId}/{name}"
    if node.store.db.execute(
        """SELECT 1 FROM tasks WHERE owner=? AND json_extract(request,'$.sender')=?
           AND status IN ('ready','running','waiting','waiting_children') LIMIT 1""",
        (owner, address),
    ).fetchone():
        raise ValueError("请先完成或取消与此联系人的进行中任务")


def update(node, name, address, allowed, *, certificate=None):
    cfg = node.cfg
    peer, other = address.split("/")
    contact = cfg.agents[name].contacts
    path, change = editable(node)
    if certificate is None:
        if address not in contact:
            raise ValueError("未知联系人")
        if allowed is None or not set(contact[address]).issubset(allowed):
            ensure_idle(node, name, address)
    else:
        if peer == cfg.nodeId:
            raise ValueError("不能与本节点配对")
        target, cert = checked_pin(node, peer, certificate)
        allowed = contact.get(address, [])  # Re-pairing must not change capability grants.
    edited = change.agents[name].contacts
    if allowed is None:
        del edited[address]
        if peer == cfg.nodeId:
            reverse = f"{peer}/{name}"
            ensure_idle(node, other, reverse)
            change.agents[other].contacts.pop(reverse, None)
        if change.direct and peer not in change.peers:
            remaining = [p for p in change.direct.peers if p != peer]
            if remaining:
                change.direct.peers = remaining
            else:
                change.direct = None
    else:
        edited[address] = allowed
    # Revalidate runner dependencies, addresses, and capability names before writing.
    change = Config.model_validate(change.model_dump())
    if certificate is not None and not target.exists():
        save(target, cert.public_bytes(serialization.Encoding.PEM))
    save(path, (change.model_dump_json(indent=2) + "\n").encode())
    cfg.agents[name].contacts = change.agents[name].contacts
    if peer == cfg.nodeId:
        cfg.agents[other].contacts = change.agents[other].contacts
    cfg.direct = change.direct
    if allowed is None:
        node.store.prune_paths()
        with node.store.db as db:
            for row in db.execute("SELECT * FROM events WHERE state='queued'").fetchall():
                node.store._eligible(row)
    node.sync_links()
