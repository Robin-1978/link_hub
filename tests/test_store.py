import hashlib
import json
import subprocess
import sys
import time

import pytest

from link_node import attachment_store
from link_node.__main__ import Node
from link_node.config import Agent, Config, Hub, Runner, initialize
from link_node.events import Event
from link_node.local import create_home
from link_node.store import Store
from link_node.transport import accept, request


@pytest.fixture
def local(tmp_path):
    cfg = Config(
        nodeId="lab",
        agents={
            "one": Agent(token="1" * 32, contacts={"lab/two": ["check"], "lab/three": []}),
            "two": Agent(token="2" * 32, contacts={"lab/one": ["check"], "lab/three": []}),
            "three": Agent(token="3" * 32, contacts={"lab/one": [], "lab/two": []}),
        },
        rooms={"team": ["lab/one", "lab/two", "lab/three"]},
    )
    store = Store(tmp_path / "data", cfg)
    yield store
    store.db.close()


def task(db):
    return db.send("lab/one", "lab/two", "Verify draft", "request_task", capability="check")[
        "eventId"
    ]


def test_audit_log_has_non_content_work_records(local):
    sent = local.send("lab/one", "lab/two", "private text", "message")
    page = local.audit_log(limit=10)
    entries = [item for item in page["entries"] if item["eventId"] == sent["eventId"]]
    assert entries and entries[-1]["action"] == "event.appended"
    assert "private text" not in json.dumps(entries)
    assert local.audit_log(after=entries[-1]["seq"])["entries"] == []


def test_thread_selection_retries_and_history_scope(local):
    a, b = "lab/one", "lab/two"
    first = local.send(a, b, "one", "request_task", capability="check")
    again = local.send(a, b, "two", "request_task", capability="check")
    assert again["threadId"] == first["threadId"] and again["caseId"] != first["caseId"]
    new = local.send(a, b, "three", "message", newThread=True, clientRequestId="new")
    assert new["threadId"] != first["threadId"]
    with pytest.raises(ValueError):
        local.send(a, b, "ambiguous", "message", newThread=True, replyTo=first["eventId"])
    reply = local.send(b, a, "four", "message", replyTo=first["eventId"])
    assert reply["threadId"] == first["threadId"] and reply["caseId"] == first["caseId"]
    assert local.send(a, b, "three", "message", newThread=True, clientRequestId="new") == new
    local.send(a, "lab/three", "other contact", "message", threadId=first["threadId"])
    local.send(a, "#team", "room", "message", threadId=first["threadId"])
    for owner, peer in [(a, b), (b, a)]:
        page = local.threads(owner, peer, limit=1)
        (item,) = page["threads"]
        assert item["threadId"] == first["threadId"] and item["title"] == "one"
        assert item["count"] == 3
        older = local.threads(owner, peer, before=page["nextBefore"])
        assert older["nextBefore"] is None and older["threads"][0]["title"] == "three"
        page = local.history(owner, peer, 2, threadId=first["threadId"])
        assert [e["text"] for e in page["events"]] == ["two", "four"]
        page = local.history(owner, peer, 2, page["nextBefore"], first["threadId"])
        assert [e["text"] for e in page["events"]] == ["one"]
    del local.cfg.agents["one"].contacts[b]
    with pytest.raises(ValueError):
        local.threads(a, b)


def test_ownership_handoff_and_stale_claim(local):
    t = task(local)
    with pytest.raises(ValueError):
        local.claim("lab/three", t, 1)
    a = local.claim("lab/two", t, 1)
    with pytest.raises(ValueError):
        local.claim("lab/two", t, 1)
    saved = local.finish("lab/two", t, a["claim"], "draft v2", status="ready")
    b = local.claim("lab/two", t, saved["version"])
    assert b["checkpoint"] == "draft v2"
    with pytest.raises(ValueError):
        local.finish("lab/two", t, a["claim"], "stale")
    local.finish("lab/two", t, b["claim"], "verified")
    with pytest.raises(ValueError):
        local.finish("lab/two", t, b["claim"], "duplicate")
    result = local.read("lab/one")["events"]
    assert [r["kind"] for r in result] == ["started", "started", "result"]
    assert not any("claim" in r for r in result)
    assert "draft v2" not in json.dumps(result)


def test_private_thread_and_room(local):
    first = local.send("lab/one", "lab/two", "private", "message")
    shared = local.send("lab/one", "#team", "review v1", "proposal", threadId=first["threadId"])
    assert shared["recipients"] == ["lab/two", "lab/three"]
    assert [m["text"] for m in local.read("lab/three", threadId=first["threadId"])["events"]] == [
        "review v1"
    ]
    assert len(local.read("lab/two")["events"]) == 2
    page = local.read("lab/two", limit=1)
    assert local.read("lab/two", page["nextCursor"])["events"][0]["kind"] == "proposal"
    local.cfg.rooms["team"].remove("lab/three")
    assert not local.read("lab/three")["events"]
    with pytest.raises(ValueError):
        local.send("lab/three", "#team", "no", "message")


def test_room_message_retry_does_not_repeat_fanout(local):
    def send():
        return local.send("lab/one", "#team", "shared", "message", clientRequestId="room-1")

    first = send()
    assert send() == first
    for user in ("lab/two", "lab/three"):
        assert len(local.read(user)["events"]) == 1
    with pytest.raises(ValueError, match="conflicting"):
        local.send("lab/one", "#team", "edited", "message", clientRequestId="room-1")


def test_attachments_are_chunked_bound_and_hash_checked(local):
    data = b"hello attachment"
    metadata = {
        "id": "att-1",
        "name": "hello.txt",
        "mime": "text/plain",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    with pytest.raises(ValueError, match="offset"):
        local.attachments.stage("lab/one", metadata, 1, data[:1])
    partial = local.attachments.stage("lab/one", metadata, 0, data[:5])
    assert partial == local.attachments.stage("lab/one", metadata, 0, data[:5])
    with pytest.raises(ValueError):
        local.attachments.stage("lab/one", metadata, 0, b"wrong")
    done = local.attachments.stage("lab/one", metadata, 5, data[5:], complete=True)
    assert done == local.attachments.stage("lab/one", metadata, 0, data[:5])
    with pytest.raises(ValueError):
        local.attachments.stage("lab/one", metadata, 0, b"wrong")
    sent = local.send("lab/one", "lab/two", "see attached", "message", attachments=[metadata])
    row = local.attachments.row("lab/one", metadata["id"])
    assert row["recipient"] == "lab/two" and row["event_id"] == sent["eventId"]
    chunk = local.attachments.read_for_peer("lab", metadata["id"], 0, 5)
    assert chunk["data"] == data[:5] and chunk["nextOffset"] == 5
    assert local.attachments.read_for_peer("lab", metadata["id"], 5, 64)["data"] == data[5:]
    with pytest.raises(ValueError, match="authorized"):
        local.attachments.read_for_peer("other", metadata["id"])


def test_same_node_recipient_can_read_attachment(local):
    data = b"same node attachment"
    metadata = {
        "id": "same-node-attachment",
        "name": "screenshot.png",
        "mime": "image/png",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    local.attachments.stage("lab/one", metadata, 0, data, complete=True)
    sent = local.send("lab/one", "lab/two", "截图", "message", attachments=[metadata])

    row = local.attachments.row("lab/two", metadata["id"])
    assert row["owner"] == "lab/one"
    assert row["recipient"] == "lab/two"
    assert row["event_id"] == sent["eventId"]
    assert local.attachments.read_local("lab/two", metadata["id"], 0, 64)["data"] == data
    with pytest.raises(ValueError, match="unknown attachment"):
        local.attachments.read_local("lab/three", metadata["id"])


def test_clear_thread_removes_only_local_history_and_keeps_shared_attachment(local):
    data = b"temporary screenshot"
    metadata = {
        "id": "clear-thread-attachment",
        "name": "test.png",
        "mime": "image/png",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    local.attachments.stage("lab/one", metadata, 0, data, complete=True)
    sent = local.send("lab/one", "lab/two", "remove me", "message", attachments=[metadata])
    assert local.history("lab/one", "lab/two", 25, threadId=sent["threadId"])["events"]

    result = local.clear_thread("lab/one", "lab/two", sent["threadId"])

    assert result["removed"] == 1
    assert local.history("lab/one", "lab/two", 25, threadId=sent["threadId"])["events"] == []
    # The same-node recipient copy still references the shared physical blob.
    assert local.attachments.stats()["count"] == 1
    # The recipient's local copy is an independent history and is not erased.
    assert local.history("lab/two", "lab/one", 25, threadId=sent["threadId"])["events"]


def test_attachment_quota_evicts_oldest_blob(local, monkeypatch):
    monkeypatch.setattr(attachment_store, "MAX_STORAGE", 6)
    def metadata(ident, value):
        return {
            "id": ident,
            "name": f"{ident}.txt",
            "mime": "text/plain",
            "size": 3,
            "sha256": hashlib.sha256(value).hexdigest(),
        }
    first = metadata("quota-1", b"one")
    second = metadata("quota-2", b"two")
    third = metadata("quota-3", b"six")
    local.attachments.stage("lab/one", first, 0, b"one", complete=True)
    local.attachments.stage("lab/one", second, 0, b"two", complete=True)
    with local.db:
        local.db.execute("UPDATE attachments SET accessed=1 WHERE id=?", (first["id"],))
        local.db.execute("UPDATE attachments SET accessed=2 WHERE id=?", (second["id"],))
    local.attachments.stage("lab/one", third, 0, b"six", complete=True)
    assert local.attachments.row("lab/one", first["id"])["state"] == "evicted"
    assert local.attachments.stats()["bytes"] == 6


def test_denied_task_rolls_back_outbox(local):
    with pytest.raises(ValueError, match="capability"):
        local.send("lab/one", "lab/two", "no", "request_task", capability="deploy")
    assert local.db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
    with pytest.raises(ValueError):
        local.send("lab/one", "lab/two", "no", "request_task", capability="check", ttl=0)


def test_failed_claim_rolls_back_event_revision_and_audit(local, monkeypatch):
    task_id = task(local)
    revision = local.device_revision("lab/one")
    audit = local.audit_log()
    original = local.audit

    def fail(actor, action, *args):
        if action == "task.claimed":
            raise RuntimeError("simulated audit failure")
        return original(actor, action, *args)

    monkeypatch.setattr(local, "audit", fail)
    with pytest.raises(RuntimeError, match="audit failure"):
        local.claim("lab/two", task_id, 1)
    assert local.task("lab/two", task_id)["status"] == "ready"
    assert local.device_revision("lab/one") == revision
    assert local.audit_log() == audit
    assert local.read("lab/one")["events"] == []


def test_crash_never_reexecutes_unconfirmed(local, tmp_path):
    t = task(local)
    original = local.claim("lab/two", t, 1)
    local.db.close()
    copy = Store(tmp_path / "data", local.cfg)
    row = copy.task("lab/two", t)
    assert row["status"] == "blocked"
    assert copy.next_auto("lab/two") is None
    with pytest.raises(ValueError):
        copy.finish("lab/two", t, original["claim"], "late")
    released = copy.recover("lab/two", t, row["version"])
    assert released["status"] == "ready"
    copy.db.close()


def test_cancel_invalidates_claim(local):
    t = task(local)
    a = local.claim("lab/two", t, 1)
    local.cancel("lab/two", t, a["version"])
    with pytest.raises(ValueError):
        local.finish("lab/two", t, a["claim"], "late")
    assert local.read("lab/one")["events"][-1]["kind"] == "canceled"


def test_only_requester_can_wake_waiting_task(local):
    local.cfg.agents["two"].runner = Runner(kind="json", argv=["unused"], auto=["check"])
    t = task(local)
    job = local.next_auto("lab/two")
    req = job["request"]
    local.finish("lab/two", t, job["claim"], "source?", status="waiting", background=True)
    reply = {
        "sender": "lab/one",
        "to": "lab/two",
        "text": "source v2",
        "kind": "message",
        "threadId": req["threadId"],
        "caseId": req["caseId"],
        "replyTo": local.task("lab/two", t)["question"],
    }
    for mismatch in [
        {"replyTo": t},
        {"sender": "lab/three"},
        {"threadId": "wrong"},
        {"caseId": "wrong"},
        {"replyTo": "wrong"},
        {"kind": "evidence"},
        {"to": "#team"},
    ]:
        local.send(**(reply | mismatch))
        assert local.next_auto("lab/two") is None
    local.send(**reply)
    assert local.next_auto("lab/two")["checkpoint"] == "source?"
    assert local.next_auto("lab/two") is None


def test_duplicate_delivery_and_identity(local):
    e = Event(
        sender="lab/one",
        to="lab/two",
        caseId="review",
        kind="request_task",
        text="test",
        capability="check",
        expiresAt=int(time.time()) + 60,
    )
    for _ in range(10):
        assert "result" in accept(local, "lab", request(e))
    assert len(local.read("lab/two")["events"]) == 1
    e.text = "conflicting retry"
    assert "error" in accept(local, "lab", request(e))
    assert "error" in accept(local, "impostor", request(e))
    e.to = "lab/three"
    assert "error" in accept(local, "lab", request(e))


def test_transport_and_token_policy(tmp_path):
    with pytest.raises(ValueError):
        Hub(url="ws://public.example/link", token="x" * 32)
    with pytest.raises(ValueError):
        Config(nodeId="lab", agents={"one": Agent(token="a" * 32), "two": Agent(token="a" * 32)})
    home = tmp_path / "home"
    initialize(home, "test", ["alice"])
    node = Node(home)
    with pytest.raises(ValueError):
        node.call("bad", "list_peers", {})
    assert node.call(node.cfg.agents["alice"].token, "list_peers", {})["self"] == "test/alice"
    node.store.db.close()
    with pytest.raises(FileExistsError):
        initialize(home, "test", ["alice"])


def test_task_id_collision_and_path_names(local):
    t = task(local)
    req = Event.model_validate_json(local.task("lab/two", t)["request"])
    req.to = "lab/one"
    req.sender = "lab/two"
    assert "error" in accept(local, "lab", request(req))
    req.to = "lab/two"
    req.sender = "lab/three"
    local.cfg.agents["two"].contacts["lab/three"] = ["check"]
    assert "error" in accept(local, "lab", request(req))
    assert len(local.read("lab/two")["events"]) == 1
    for invalid in [".", "..", "../node.json", "/tmp/foo"]:
        with pytest.raises(ValueError):
            Event.model_validate(req.model_dump() | {"eventId": invalid})


def test_expired_tasks_and_late_results(local, monkeypatch):
    t, other = task(local), task(local)
    a = local.claim("lab/two", t, 1)
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 3601)
    with pytest.raises(ValueError, match="expired"):
        local.finish("lab/two", t, a["claim"], "late")
    local.finish("lab/two", t, a["claim"], "verify", status="blocked")
    assert local.read("lab/one")["events"][-1]["kind"] == "blocked"
    with pytest.raises(ValueError, match="expired"):
        local.claim("lab/two", other, 1)
    assert local.read("lab/two")["events"][-1]["task"]["status"] == "expired"


def test_recovery_cli(local, tmp_path):
    home = tmp_path / "private"
    create_home(home)
    (home / "node.json").write_text(local.cfg.model_dump_json())
    db = Store(home / "node.sqlite", local.cfg)
    t = task(db)
    db.claim("lab/two", t, 1)
    db.db.close()
    args = [sys.executable, "-m", "link_node", "recover", str(home), "two", t, "3"]
    assert json.loads(subprocess.check_output(args))["status"] == "ready"
    assert subprocess.run(args, check=False, capture_output=True).returncode != 0
    db = Store(home / "node.sqlite", local.cfg)
    assert db.task("lab/two", t)["automatic"] == 0
    assert db.claim("lab/two", t, 4)["taskId"] == t
    db.db.close()


def test_offline_outbox_reopens_and_rechecks_contacts(tmp_path):
    cfg = Config(
        nodeId="west",
        hub=Hub(url="wss://hub.example/link", token="a" * 32),
        agents={"user": Agent(token="b" * 32, contacts={"east/user": []})},
    )
    path = tmp_path / "node.sqlite"
    store = Store(path, cfg)
    sent = store.send("west/user", "east/user", "offline", "message")
    store.db.close()
    copy = Store(path, cfg)
    assert copy.pending("east")[1].eventId == sent["eventId"]
    cfg.agents["user"].contacts.clear()
    assert copy.pending("east") is None
    assert copy.db.execute("SELECT state FROM events").fetchone()[0] == "rejected"
    copy.db.close()
