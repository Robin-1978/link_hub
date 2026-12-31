"""The receiver owns project membership and one-way trust, independent of the task wording."""

import json
import time

import pytest
from test_devices import attach, bind, call, enable_chat_runner, running, site  # noqa: F401

from link_node import contacts
from link_node.__main__ import Node
from link_node.config import initialize
from link_node.device_api import Session
from link_node.events import Event


@pytest.fixture
def local(tmp_path):
    home = tmp_path / "dev"
    initialize(home, "dev", ["codex", "opencode", "bot"], human="owner")
    enable_chat_runner(home)
    path = home / "node.json"
    config = json.loads(path.read_text())
    for name, agent in config["agents"].items():
        if name != "owner":
            agent["project"] = "operations" if name == "bot" else "app"
    path.write_text(json.dumps(config))
    node = Node(home)
    for a, b in [("bot", "codex"), ("bot", "opencode"), ("codex", "opencode"), ("owner", "bot")]:
        contacts.connect_local(node, a, b)
    yield node
    node.store.db.close()


def send(node, source="codex", target="bot", **kw):
    result = node.operate(source, "send", {"to": f"dev/{target}", "text": "run tests", "work": kw})
    return result["eventId"]


def decide(node, item, action):
    node.management.owner_action(
        "collaboration", json.dumps({"id": item["id"], "action": action}).encode()
    )


def test_recent_work_is_scoped_to_admin_and_agrees_with_the_sender(local):
    phone = Session(local, {"owner": "owner", "admin": True, "writable": True})
    assert "latestWork" not in phone.identity("codex")
    first = send(local)

    def check(sender, receiver):
        outgoing = phone.identity("codex")["latestWork"]
        incoming = phone.identity("bot")["latestWork"]
        assert outgoing["state"] == local.store.reply_status("dev/codex", first)["state"] == sender
        assert incoming["state"] == receiver
        assert incoming["incoming"] and not outgoing["incoming"]
        assert outgoing["eventId"] == incoming["eventId"] == first
        assert outgoing["caseId"] == incoming["caseId"]
        assert incoming["peer"] == "dev/codex"
        assert "run tests" not in json.dumps([incoming, outgoing])

    check("waiting_approval", "waiting_approval")
    decide(local, local.store.collaborations.list()[0], "approve")
    check("ready", "ready")
    job = local.store.next_auto("dev/bot")
    check("running", "running")
    local.store.finish("dev/bot", first, job["claim"], "done")
    check("completed", "completed")
    for admin, writable in [(False, True), (True, False)]:
        device = Session(local, {"owner": "codex", "admin": admin, "writable": writable})
        assert "latestWork" not in device.identity("codex")
    del local.cfg.agents["codex"].contacts["dev/bot"]
    assert "latestWork" not in phone.identity("codex")


def test_approval_scope_and_revocation(local):
    store = local.store
    first = send(local)
    assert store.task("dev/bot", first)["status"] == "approval"
    assert store.next_auto("dev/bot") is None
    with pytest.raises(ValueError):
        store.claim("dev/bot", first, 1)
    (waiting,) = store.collaborations.list()
    assert waiting["source"] == "dev/@app" and waiting["target"] == "dev/@operations"
    assert waiting["preview"] == "run tests"
    with pytest.raises(ValueError):
        local.operate("bot", "collaboration", {"id": waiting["id"], "action": "approve"})
    decide(local, waiting, "approve")
    with pytest.raises(ValueError):
        decide(local, waiting, "approve")
    job = store.next_auto("dev/bot")
    assert job["taskId"] == first
    store.finish("dev/bot", first, job["claim"], "done")
    assert store.task("dev/bot", send(local, "opencode", capability="deploy"))["status"] == "ready"
    reverse = send(local, "bot", "codex")
    assert store.task("dev/codex", reverse)["status"] == "approval"
    pending, active = store.collaborations.list()
    decide(local, pending, "reject")
    assert store.task("dev/codex", reverse)["status"] == "canceled"
    running = store.next_auto("dev/bot")
    decide(local, active, "revoke")
    assert store.task("dev/bot", running["taskId"])["status"] == "canceled"
    assert store.task("dev/bot", first)["status"] == "completed"
    assert store.collaborations.list() == []
    assert store.task("dev/bot", send(local))["status"] == "approval"
    with pytest.raises(ValueError):
        decide(local, waiting, "approve")


def test_same_project_and_chat_do_not_create_approvals(local):
    ident = send(local, "codex", "opencode")
    assert local.store.claim("dev/opencode", ident, 1)["request"]["text"] == "run tests"
    local.operate("codex", "send", {"to": "dev/bot", "text": "hello"})
    assert local.store.next_chat("dev/bot")[1].text == "hello"
    assert not local.store.collaborations.list()
    with pytest.raises(ValueError):
        send(local, "owner", "bot")


def test_expiry_and_membership_change(local):
    store = local.store
    ident = send(local)
    (item,) = store.collaborations.list()
    with store.db:
        store.db.execute(
            "UPDATE tasks SET request=json_set(request,'$.createdAt',1,'$.expiresAt',2) WHERE id=?",
            (ident,),
        )
    with pytest.raises(ValueError):
        decide(local, item, "approve")
    assert store.task("dev/bot", ident)["status"] == "expired"
    send(local)
    (item,) = store.collaborations.list()
    decide(local, item, "approve")
    local.cfg.agents["opencode"].project = "another"
    assert store.next_auto("dev/bot") is None
    store.collaborations.prune()
    assert not store.collaborations.list()


async def test_remote_named_like_local_project_needs_admin(site):  # noqa: F811
    enable_chat_runner(site[1] / "east")
    async with running(site) as (node, owner):
        node.cfg.agents["bot"].project = "app"
        node.cfg.agents["bot"].contacts["west/app"] = []
        node.cfg.peerProjects["west/app"] = "app"
        event = Event(
            sender="west/app",
            to="east/bot",
            kind="request_task",
            caseId="work",
            capability="project",
            text="check this",
            expiresAt=int(time.time()) + 600,
        )
        node.store.receive(event)
        (request,) = node.store.collaborations.list()
        assert request["source"] == "west/@app" and request["target"] == "east/@app"
        ticket, token, _ = await bind(site, node, owner, admin=True)
        async with attach(site, ticket, token, "phone") as phone:
            snap = (await call(phone, "sync.snapshot"))["result"]
            assert snap["admin"]["collaborations"] == [request]
            payload = {"id": request["id"], "action": "approve"}
            readonly = Session(node, {"owner": "robin", "admin": 1, "writable": 0, "id": "other"})
            assert "collaborations" not in readonly.version()[1]["admin"]
            result = await readonly.reply(
                {
                    "jsonrpc": "2.0",
                    "method": "admin.action",
                    "id": "c",
                    "params": {"operation": "collaboration", "data": payload},
                }
            )
            assert "error" in result
            reply = await call(phone, "admin.action", operation="collaboration", data=payload)
            assert reply["result"]["ok"]
            assert node.store.collaborations.list()[0]["approved"]
            assert node.store.task("east/bot", event.eventId)["status"] != "approval"


def test_native_context_stays_inside_the_current_approval(local):
    from link_node.sessions import NativeSession

    store = local.store
    chat = {"to": "dev/bot", "sender": "dev/codex", "threadId": "topic", "kind": "message"}
    before = NativeSession(local, chat)
    before.remember("discussion")
    before.save()
    sent = local.operate(
        "codex", "send", {"to": chat["to"], "threadId": "topic", "text": "check", "work": {}}
    )
    (grant,) = store.collaborations.list()
    decide(local, grant, "approve")
    job = store.next_auto("dev/bot")
    assert job["taskId"] == sent["eventId"]
    session = NativeSession(local, job["request"])
    assert session.id is None
    session.remember("approved")
    session.save()
    assert NativeSession(local, chat).id == "approved"
    decide(local, grant, "revoke")
    session.save()
    assert NativeSession(local, chat).id != "approved"
    assert not store.db.execute(
        "SELECT 1 FROM native_sessions WHERE native_id='approved'"
    ).fetchone()
