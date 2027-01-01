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
    assert "workSummary" not in phone.identity("codex")
    first = send(local)

    def check(sender, receiver):
        outgoing = phone.identity("codex")["workSummary"]["item"]
        incoming = phone.identity("bot")["workSummary"]["item"]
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
        assert "workSummary" not in device.identity("codex")
    del local.cfg.agents["codex"].contacts["dev/bot"]
    assert "workSummary" not in phone.identity("codex")


async def test_work_summary_keeps_an_older_question_ahead_of_completed_work(local):
    phone = Session(local, {"owner": "owner", "admin": True, "writable": True})
    a = send(local, "codex", "opencode")
    first = local.store.claim("dev/opencode", a, 1)
    b = send(local, "codex", "opencode")
    second = local.store.claim("dev/opencode", b, 1)
    local.store.finish("dev/opencode", b, second["claim"], "second done")
    local.store.finish("dev/opencode", a, first["claim"], "which branch?", "waiting")
    for name, state in [("codex", "input_required"), ("opencode", "waiting_input")]:
        summary = phone.identity(name)["workSummary"]
        assert summary["total"] == 2 and summary["item"]["eventId"] == a
        assert summary["item"]["state"] == state
        assert "run tests" not in json.dumps(summary)
        req = {
            "jsonrpc": "2.0",
            "method": "work.list",
            "id": "x",
            "params": {"agent": name, "limit": 1},
        }
        page = (await phone.reply(req))["result"]
        assert page["more"] and page["items"][0]["eventId"] == a
        assert page["items"][0]["title"] == "run tests"
        req["params"]["offset"] = 1
        page = (await phone.reply(req))["result"]
        assert not page["more"] and page["items"][0]["eventId"] == b
    for admin, writable in [(True, False), (False, True)]:
        tablet = Session(local, {"owner": "owner", "admin": admin, "writable": writable})
        assert "error" in await tablet.reply(req)
    assert not local.store.read("dev/owner")["events"]
    question = local.store.reply_status("dev/codex", a)["reply"]
    local.operate(
        "codex",
        "send",
        {
            "to": "dev/opencode",
            "text": "main",
            "replyTo": question["eventId"],
            "threadId": question["threadId"],
            "caseId": question["caseId"],
        },
    )
    assert phone.identity("codex")["workSummary"]["item"]["state"] == "running"
    assert phone.identity("opencode")["workSummary"]["item"]["state"] == "ready"


def test_unchanged_snapshot_reuses_work_without_replaying_lost_access(local, monkeypatch):
    phone = Session(local, {"owner": "owner", "admin": True, "writable": True})
    send(local)
    old = phone.identity("codex")
    phone.previous = ((), {"admin": {"identities":[old]}})
    called = []
    original = local.store.work_items

    def record(owner):
        called.append(owner)
        return original(owner)

    monkeypatch.setattr(local.store, "work_items", record)
    assert phone.identity("codex")["workSummary"] == old["workSummary"]
    assert not called
    decide(local, local.store.collaborations.list()[0], "approve")
    assert phone.identity("codex")["workSummary"]["item"]["state"] == "ready"
    assert called == ["dev/codex"]
    del local.cfg.agents["codex"].contacts["dev/bot"]
    assert "workSummary" not in phone.identity("codex")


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


async def test_worker_crash_is_local_and_does_not_replay_or_interrupt_manual_work(local):
    import asyncio

    from test_console import wait

    task = send(local)
    decide(local, local.store.collaborations.list()[0], "approve")
    local.store.next_auto("dev/bot")
    manual = send(local)
    local.store.claim("dev/bot", manual, 1)

    async def fail():
        raise RuntimeError("simulated provider failure")

    other = asyncio.create_task(asyncio.sleep(60))
    local.workers.update(bot=asyncio.create_task(fail()), codex=other)
    maintenance = asyncio.create_task(local.maintain())
    try:
        await wait(lambda: "bot" not in local.workers)
        assert not maintenance.done() and not other.done()
        assert local.store.task("dev/bot", task)["status"] == "blocked"
        assert local.store.task("dev/bot", manual)["status"] == "running"
        assert local.store.next_auto("dev/bot") is None
        assert local.store.reply_status("dev/codex", task)["state"] == "blocked"
    finally:
        maintenance.cancel()
        other.cancel()
        await asyncio.gather(maintenance, other, return_exceptions=True)


def test_idle_device_skips_sql_and_keeps_live_and_durable_changes(local):
    phone = Session(local, {"id": "phone", "owner": "owner", "admin": True, "writable": True})
    phone.previous = phone.version()
    assert phone.changed() is None
    traced = []
    local.store.db.set_trace_callback(traced.append)
    try:
        assert phone.changed() is None
        assert not traced
        phone.version()  # Explicit snapshots bypass the idle check.
        assert traced and all(sql.lstrip().startswith("SELECT") for sql in traced)
    finally:
        local.store.db.set_trace_callback(None)
    local.requests.revision += 1
    # No visible project changed on this phone.
    assert phone.changed() is None
    send(local, "codex", "opencode")
    hint = phone.changed()
    assert hint["projects"] == []
    assert hint["changes"]["dev/codex"]["peers"] == ["dev/opencode"]
    assert phone.changed() is None
    local.store.audit("dev/codex", "test")
    assert phone.changed() is None
    local.devices.revision += 1
    assert phone.changed()["admin"] is True


def test_work_pages_preserve_priority_scope_and_stable_order(local):
    ids = [send(local, "codex", "opencode") for _ in range(12)]
    for key in ids[:4]:
        claimed = local.store.claim("dev/opencode", key, 1)
        local.store.finish("dev/opencode", key, claimed["claim"], "done")
    urgent = send(local)
    rows = []
    for start in range(0, 13, 3):
        page, total = local.store.work_items("dev/codex", 3, start)
        assert total == 13 and len(page) <= 3
        rows.extend(item["eventId"] for item in page)
    assert rows == [urgent, *reversed(ids[4:]), *reversed(ids[:4])]
    del local.cfg.agents["codex"].contacts["dev/bot"]
    page, total = local.store.work_items("dev/codex")
    assert total == 12 and page[0]["eventId"] == ids[-1]


def test_alerts_use_only_current_contacts_and_changed_results(local):
    phone = Session(local, {"id": "phone","owner":"owner","admin":True,"writable":True})
    first = send(local, "codex", "opencode")
    job = local.store.claim("dev/opencode",first,1)
    phone.previous = phone.version()
    local.store.finish("dev/opencode",first,job["claim"],"private",verification="private evidence")
    hint = phone.changed()
    assert hint["alerts"] == [{
        "kind":"result","agent":"codex","peer":"dev/opencode",
        "caseId":local.store.reply_status("dev/codex",first)["caseId"],
    }]
    assert phone.changed() is None and "private" not in str(hint)
    del local.cfg.agents["codex"].contacts["dev/opencode"]
    alerts={}
    local.store.device_changed_peers("dev/codex",0,alerts=alerts)
    assert not alerts
