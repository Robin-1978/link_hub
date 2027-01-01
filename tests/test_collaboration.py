"""Paired Agents can work together. Removing the contact revokes access."""

import asyncio
import json
import time

import pytest
from test_devices import attach, bind, call, enable_chat_runner, running, site  # noqa: F401

from link_node import contacts
from link_node.__main__ import Node
from link_node.config import LinkMcp, initialize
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
    local.store.next_auto("dev/bot")
    assert phone.identity("codex")["workSummary"]["item"]["state"] == "running"
    assert called == ["dev/codex"]
    del local.cfg.agents["codex"].contacts["dev/bot"]
    assert "workSummary" not in phone.identity("codex")


def test_paired_agents_work_in_both_directions_even_across_projects(local):
    store = local.store
    for source, target in [("codex", "bot"), ("bot", "codex"), ("codex", "opencode")]:
        key = send(local, source, target)
        assert store.task(f"dev/{target}", key)["status"] == "ready"
        assert store.reply_status(f"dev/{source}", key)["state"] == "ready"
    with pytest.raises(ValueError):
        send(local, "owner", "bot")
    with pytest.raises(ValueError):
        send(local, capability="deploy")
    assert "collaborations" not in local.management.owner_snapshot()
    assert not store.db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='collaborations'"
    ).fetchone()


async def test_remove_contact_stops_only_its_work_and_keeps_completed_results(local):
    store = local.store
    first = send(local)
    job = store.next_auto("dev/bot")
    store.finish("dev/bot", first, job["claim"], "done")
    active = send(local)
    store.next_auto("dev/bot")
    local.running[active] = asyncio.create_task(asyncio.Event().wait())
    waiting = send(local)
    reverse = send(local, "bot", "codex")
    other = send(local, "opencode")
    contacts.update(local, "bot", "dev/codex", None)
    await asyncio.sleep(0)
    assert local.running[active].cancelled()
    assert store.task("dev/bot", first)["status"] == "completed"
    assert store.task("dev/bot", active)["status"] == "canceled"
    assert store.task("dev/bot", waiting)["status"] == "canceled"
    assert store.task("dev/codex", reverse)["status"] == "canceled"
    assert store.task("dev/bot", other)["status"] == "ready"
    with pytest.raises(ValueError):
        send(local)
    with pytest.raises(ValueError):
        send(local, "bot", "codex")


def test_removal_clears_background_references_without_broadening_access(local):
    runner = local.cfg.agents["bot"].runner
    runner.linkMcp = LinkMcp(
        contacts={"dev/codex": [], "dev/opencode": []}, sources={"dev/codex": []}
    )
    (local.home / "node.json").write_text(local.cfg.model_dump_json())
    contacts.update(local, "codex", "dev/bot", None)
    assert runner.linkMcp.contacts == {"dev/opencode": []}
    assert runner.linkMcp.sources == {}
    contacts.update(local, "bot", "dev/opencode", None)
    assert runner.linkMcp is None
    assert contacts.editable(local)[1].agents["bot"].runner.linkMcp is None


def test_auto_reply_and_work_are_independent(local):
    contacts.update(local, "bot", "dev/codex", [], auto_reply=False)
    local.operate("codex", "send", {"to": "dev/bot", "text": "hello"})
    assert local.store.next_chat("dev/bot") is None
    assert local.store.next_auto("dev/bot") is None
    key = send(local)
    assert local.store.next_auto("dev/bot")["taskId"] == key


def test_upgrade_keeps_native_session_and_never_runs_unapproved_old_work(local):
    from link_node.sessions import NativeSession

    store = local.store
    key = send(local)
    req = json.loads(store.task("dev/bot", key)["request"])
    session = NativeSession(local, req)
    session.remember("existing")
    session.save()
    with store.db as db:
        db.execute("CREATE TABLE collaborations(id TEXT PRIMARY KEY)")
        db.execute("UPDATE tasks SET status='approval',automatic=0 WHERE id=?", (key,))
        db.execute("UPDATE native_sessions SET scope=json_insert(scope,'$[#]','old-grant')")
    store.db.close()
    upgraded = Node(local.home)
    try:
        assert upgraded.store.task("dev/bot", key)["status"] == "canceled"
        assert upgraded.store.next_auto("dev/bot") is None
        assert NativeSession(upgraded, req).id == "existing"
        fresh = send(upgraded)
        assert upgraded.store.next_auto("dev/bot")["taskId"] == fresh
    finally:
        upgraded.store.db.close()


async def test_remote_work_requires_the_exact_contact_without_a_second_approval(site):  # noqa: F811
    enable_chat_runner(site[1] / "east")
    async with running(site) as (node, owner):
        node.cfg.agents["bot"].project = "app"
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
        with pytest.raises(ValueError, match="contact"):
            node.store.receive(event)
        node.cfg.agents["bot"].contacts["west/app"] = []
        node.store.receive(event)
        assert node.store.task("east/bot", event.eventId)["status"] == "ready"
        with pytest.raises(ValueError, match="contact"):
            node.store.receive(event.model_copy(update={"sender": "west/other"}))
        ticket, token, _ = await bind(site, node, owner, admin=True)
        async with attach(site, ticket, token, "phone") as phone:
            snap = (await call(phone, "sync.snapshot"))["result"]
            assert "collaborations" not in snap["admin"]
            result = await call(
                phone,
                "admin.action",
                operation="collaboration",
                data={"id": "x", "action": "approve"},
            )
            assert "error" in result


def test_chat_and_work_share_context_until_removal(local):
    from link_node.sessions import NativeSession

    chat = {"to": "dev/bot", "sender": "dev/codex", "threadId": "topic", "kind": "message"}
    session = NativeSession(local, chat)
    session.remember("discussion")
    session.save()
    local.operate(
        "codex", "send", {"to": chat["to"], "threadId": "topic", "text": "check", "work": {}}
    )
    job = local.store.next_auto("dev/bot")
    assert NativeSession(local, job["request"]).id == "discussion"
    contacts.update(local, "bot", "dev/codex", None)
    session.save()
    contacts.connect_local(local, "bot", "codex")
    assert NativeSession(local, chat).id is None


async def test_worker_crash_is_local_and_does_not_replay_or_interrupt_manual_work(local):
    import asyncio

    from test_console import wait

    task = send(local)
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
