"""Lost receipts, policy changes and resuming a running collaboration."""

import asyncio
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from link_node import runners
from link_node.__main__ import Node
from link_node.config import Agent, Config, Hub, LinkMcp, Runner, initialize
from link_node.delegation import mcp_servers
from link_node.local import console_ready, node_lock
from link_node.store import Store
from link_node.transport import accept, request

A, B, C = "lab/a", "lab/b", "east/c"
SUBTASK = {"to": C, "work": {"capability": "lookup"}, "text": "code?"}


@pytest.fixture
def lab(tmp_path):
    home = tmp_path / "lab"
    initialize(home, "lab", ["a", "b"])
    node = Node(home)
    node.cfg.hub = Hub(url="wss://relay.example/link", token="h" * 32)
    node.cfg.agents["a"].contacts = {B: [], C: []}
    node.cfg.agents["b"].contacts = {A: ["check"], C: []}
    node.cfg.agents["b"].runner = Runner(
        kind="acp",
        argv=["unused"],
        auto=["check"],
        linkMcp=LinkMcp(contacts={C: ["lookup"]}, argv=[sys.executable]),
    )
    try:
        yield node
    finally:
        node.store.db.close()


@pytest.fixture
def east(tmp_path):
    cfg = Config(
        nodeId="east",
        hub=Hub(url="wss://relay.example/link", token="e" * 32),
        agents={"c": Agent(token="c" * 32, contacts={A: ["lookup"], B: ["lookup"]})},
    )
    store = Store(tmp_path / "east.sqlite", cfg)
    yield store
    store.db.close()


def restart(lab):
    lab.store.db.close()
    lab.cfg = Config.model_validate_json(lab.cfg.model_dump_json())
    lab.store = Store(lab.home / "node.sqlite", lab.cfg)


def deliver(src, dst, *, lose_receipt=False):
    seq, event = src.pending(dst.cfg.nodeId)
    assert "result" in accept(dst, src.cfg.nodeId, request(event))
    if not lose_receipt:
        src.ack(seq, True)
    return event


def start(lab):
    task = lab.store.send(A, B, "check", "request_task", capability="check")
    job = lab.store.next_auto(B)
    assert job["taskId"] == task["eventId"]
    return job


def delegate(lab, job):
    with mcp_servers(lab, job, lab.cfg.agents["b"].runner, 10):
        return lab.call(next(iter(lab.turns)), "send", SUBTASK)


def test_lost_ack_after_expiry_and_client_retry(lab, east, monkeypatch):
    now = int(time.time())
    monkeypatch.setattr(time, "time", lambda: now)

    def submit(text="query"):
        return lab.store.send(
            A, C, text, "request_task", capability="lookup", ttl=3, clientRequestId="retry-1"
        )

    ref = submit()
    restart(lab)
    assert submit() == ref
    with pytest.raises(ValueError, match="conflicting"):
        submit("another job")
    event = deliver(lab.store, east, lose_receipt=True)
    job = east.claim(C, event.eventId, 1)
    east.finish(C, event.eventId, job["claim"], "ok")
    never_sent = lab.store.send(A, C, "offline", "request_task", capability="lookup", ttl=3)
    now += 4

    def state(task):
        return lab.store.read(A, caseId=task["caseId"])["events"][0]["delivery"]

    assert state(never_sent) == "expired"
    assert state(ref) == "unknown" and lab.store.pending("east") is None
    assert deliver(east, lab.store).kind == "started"
    assert state(ref) == "delivered"
    assert deliver(east, lab.store).kind == "result"
    assert submit() == ref and len(east.read(C)["events"]) == 1


def test_revoke_before_first_send_and_disable_auto(lab):
    job = start(lab)
    delegate(lab, job)
    lab.store.send(A, B, "queued", "request_task", capability="check")
    runner = lab.cfg.agents["b"].runner
    runner.onRequest = False
    runner.linkMcp.contacts[C] = []
    restart(lab)
    assert [e["kind"] for e in lab.store.read(A)["events"]] == ["started", "blocked"]
    assert lab.store.pending("east") is None
    assert lab.store.children(B, job["taskId"])[0]["state"] == "revoked"
    assert lab.store.next_auto(B) is None
    lab.store.send(B, C, "hello", "message")
    assert lab.store.pending("east")[1].text == "hello"
    # An explicit handoff remains valid even with automatic intake disabled.
    manual = lab.store.send(A, B, "manual", "request_task", capability="check")
    claim = lab.store.claim(B, manual["eventId"], 1)
    lab.store.finish(B, claim["taskId"], claim["claim"], "draft", "ready", True)
    restart(lab)
    assert lab.store.next_auto(B)["checkpoint"] == "draft"


def test_wait_restart_and_late_child(lab, east):
    job = start(lab)
    sent = delegate(lab, job)
    side = deliver(lab.store, east)
    assert side.origin == A and side.eventId == sent["eventId"]
    assert lab.store.suspend(job)
    restart(lab)
    assert lab.store.next_auto(B) is None
    child = east.claim(C, side.eventId, 1)
    east.finish(C, side.eventId, child["claim"], "verified")
    assert deliver(east, lab.store).kind == "started"
    assert lab.store.next_auto(B) is None
    result = deliver(east, lab.store)
    restart(lab)
    resumed = lab.store.next_auto(B)
    assert resumed["taskId"] == job["taskId"]
    assert "result" in accept(lab.store, "east", request(result))
    with mcp_servers(lab, resumed, lab.cfg.agents["b"].runner, 10):
        token = next(iter(lab.turns))
        assert lab.call(token, "read_inbox", {})["events"][-1]["text"] == "verified"
        assert lab.call(token, "send", SUBTASK) == sent
        assert lab.store.pending("east") is None
    lab.store.finish(B, job["taskId"], resumed["claim"], "verified")
    assert lab.store.next_auto(B) is None
    assert [e["kind"] for e in lab.store.read(A)["events"]].count("result") == 1


def test_origin_scope_at_both_nodes(lab, east):
    job = start(lab)
    runner = lab.cfg.agents["b"].runner
    runner.linkMcp.sources = {}
    with mcp_servers(lab, job, runner, 10) as servers:
        assert servers == []
    runner.linkMcp.sources = {A: ["check"]}
    delegate(lab, job)
    _, event = lab.store.pending("east")
    east.cfg.agents["c"].origins = {A: []}
    assert "error" in accept(east, "lab", request(event))
    east.cfg.agents["c"].origins = {A: ["lookup"]}
    assert "result" in accept(east, "lab", request(event))
    with pytest.raises(ValueError):
        lab.call(lab.cfg.agents["b"].token, "send", SUBTASK | {"origin": A})


def test_cancel_stops_queued_delegation(lab):
    job = start(lab)
    delegate(lab, job)
    assert lab.store.suspend(job)
    lab.store.cancel(B, job["taskId"], lab.store.task(B, job["taskId"])["version"])
    assert lab.store.pending("east") is None
    assert lab.store.children(B, job["taskId"])[0]["state"] == "revoked"


def test_child_question_wakes_parent_then_waits_for_result(lab, east):
    parent = start(lab)
    child_id = delegate(lab, parent)["eventId"]
    assert lab.store.suspend(parent)
    deliver(lab.store, east)
    child = east.claim(C, child_id, 1)
    east.finish(C, child_id, child["claim"], "which build?", "waiting")
    deliver(east, lab.store)
    question = deliver(east, lab.store)
    assert question.kind == "question"
    resumed = lab.store.next_auto(B)
    with mcp_servers(lab, resumed, lab.cfg.agents["b"].runner, 10):
        lab.call(
            next(iter(lab.turns)),
            "send",
            {"to": C, "text": "release", "replyTo": question.eventId},
        )
    assert lab.store.suspend(resumed)
    answer = deliver(lab.store, east)
    child = east.claim(C, child_id, east.task(C, child_id)["version"])
    assert child["answerId"] == answer.eventId
    east.finish(C, child_id, child["claim"], "ok")
    deliver(east, lab.store)
    deliver(east, lab.store)
    assert lab.store.next_auto(B)["taskId"] == parent["taskId"]
    assert len(lab.store.children(B, parent["taskId"])) == 1


def test_each_question_keeps_its_own_answer(lab):
    job = start(lab)
    req = job["request"]
    task = job["taskId"]
    scope = {"threadId": req["threadId"], "caseId": req["caseId"]}

    def question(job):
        lab.store.finish(B, task, job["claim"], "which?", status="waiting", background=True)
        return lab.store.read(A)["events"][-1]["eventId"]

    first = question(job)
    reply = lab.store.send(A, B, "text", "message", replyTo=first, **scope)
    for _ in range(10):
        lab.store.send(A, B, "notes", "evidence", **scope)
    resumed = lab.store.next_auto(B)
    assert resumed["answerId"] == reply["eventId"]
    assert lab.store.answer(B, req, resumed["answerId"])["text"] == "text"
    second = question(resumed)
    for ref in (first, task):
        lab.store.send(A, B, "late", "message", replyTo=ref, **scope)
        assert lab.store.next_auto(B) is None
    lab.store.send(A, B, "right", "message", replyTo=second, **scope)
    resumed = lab.store.next_auto(B)
    assert lab.store.answer(B, req, resumed["answerId"])["text"] == "right"


def test_takeover_and_expired_claim(lab, monkeypatch):
    job = start(lab)
    with pytest.raises(ValueError):
        lab.store.claim(B, job["taskId"], job["version"], takeover=True)
    ref = lab.store.send(A, B, "manual", "request_task", capability="check")
    task = ref["eventId"]
    old = lab.store.claim(B, task, 1)
    new = lab.store.claim(B, task, old["version"], takeover=True)
    with pytest.raises(ValueError):
        lab.store.finish(B, task, old["claim"], "late")
    monkeypatch.setattr(time, "time", lambda: new["request"]["expiresAt"] + 1)
    assert lab.store.read(B, caseId=ref["caseId"])["events"][0]["task"]["status"] == "blocked"
    assert lab.store.read(A, caseId=ref["caseId"])["events"][-1]["kind"] == "blocked"


async def test_simultaneous_reverse_requests_do_not_hold_both_workers(lab, monkeypatch):
    # Two actual queues and workers. Replace only the external model processes.
    other = "lab/d"
    lab.cfg.agents["a"].contacts[other] = []
    for owner, peer in [(B, other), (other, B)]:
        lab.cfg.agents[owner[-1]] = Agent(
            token=owner[-1] * 32,
            contacts={A: ["check"], peer: ["lookup"]},
            runner=Runner(
                kind="acp",
                argv=["unused"],
                auto=["check", "lookup"],
                linkMcp=LinkMcp(contacts={peer: ["lookup"]}, argv=[sys.executable]),
            ),
        )
        lab.store.send(A, owner, "inspect", "request_task", capability="check")
    children = []
    lookups = set()
    both_released = asyncio.Event()

    async def invoke(runner, work, payload, *, servers, session):
        req = payload["request"]
        if req["capability"] == "lookup":
            assert not servers
            # Neither reply may short-circuit the other parent's suspension.
            # Both workers must be free to run their child before either returns.
            lookups.add(req["to"])
            if lookups == {B, other}:
                both_released.set()
            await both_released.wait()
            if req["to"] == B:
                return {"text": "confirmed", "verification": "test passed"}
            return {"text": "confirmed"}
        if "subtasks" in payload:
            reply = payload["subtasks"][0]["reply"]
            assert reply["kind"] == "result"
            return {"text": reply["text"], "verification": "summary"}
        token = json.loads(Path(servers[0]["args"][-1]).read_text())["token"]
        peer = other if req["to"] == B else B
        children.append(lab.call(token, "send", SUBTASK | {"to": peer}))
        await asyncio.Event().wait()

    monkeypatch.setattr(runners, "invoke", invoke)
    monkeypatch.setattr(runners, "CHILD_GRACE", 0.05)
    workers = [
        asyncio.create_task(runners.worker(lab, name, lab.cfg.agents[name].runner))
        for name in ("b", "d")
    ]
    try:

        async def results():
            while True:
                answers = [e for e in lab.store.read(A)["events"] if e["kind"] == "result"]
                if len(answers) == 2:
                    return answers
                await asyncio.sleep(0.02)

        answers = await asyncio.wait_for(results(), 4)
        by_sender = {e["sender"]: e for e in answers}
        assert by_sender[other]["verification"] == "summary"
        assert not by_sender[B].get("verification")
        assert by_sender[B]["text"] == "confirmed\nsummary"
        assert len(children) == 2
        assert not lab.turns and not lab.running
    finally:
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)


def test_sigterm_stops_runner(tmp_path):
    home = tmp_path / "node"
    initialize(home, "lab", ["a", "b"])
    cfg = Config.model_validate_json((home / "node.json").read_text())
    cfg.agents["a"].contacts = {B: []}
    cfg.agents["b"].contacts = {A: ["check"]}
    cfg.agents["b"].runner = Runner(
        kind="json",
        auto=["check"],
        argv=[
            sys.executable,
            "-c",
            (
                "from pathlib import Path\nimport time,sys\nsys.stdin.read()\n"
                "Path('began').touch()\ntime.sleep(1)\nPath('finished').touch()"
            ),
        ],
    )
    (home / "node.json").write_text(cfg.model_dump_json())
    store = Store(home / "node.sqlite", cfg)
    task = store.send(A, B, "inspect", "request_task", capability="check")["eventId"]
    store.db.close()
    work = home / "work/b" / task
    proc = subprocess.Popen([sys.executable, "-m", "link_node", "serve", str(home)])
    try:
        until = time.monotonic() + 6
        while not (work / "began").exists() and proc.poll() is None and time.monotonic() < until:
            time.sleep(0.02)
        assert (work / "began").exists()
        proc.terminate()
        status = proc.wait(timeout=5)
        if sys.platform == "win32":
            # Popen.terminate uses TerminateProcess, without Python cleanup.
            assert status != 0
            assert not console_ready(home)
            with node_lock(home):
                pass
        else:
            assert status == 0
            assert not (home / "node.sock").exists()
        time.sleep(1.1)
        assert not (work / "finished").exists()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_upgrade_legacy_outbox_and_reopen(lab, tmp_path):
    path = tmp_path / "legacy.sqlite"
    legacy = sqlite3.connect(path)
    legacy.executescript("""
        CREATE TABLE events(seq INTEGER PRIMARY KEY,owner TEXT,id TEXT,peer TEXT,thread TEXT,
        body TEXT NOT NULL,state TEXT NOT NULL,UNIQUE(owner,id,peer));
        CREATE TABLE tasks(id TEXT PRIMARY KEY,owner TEXT NOT NULL,request TEXT NOT NULL,
        version INTEGER DEFAULT 1,status TEXT DEFAULT 'ready',claim TEXT,
        checkpoint TEXT DEFAULT '',automatic INTEGER NOT NULL);
    """)
    ref = lab.store.send(A, C, "query", "request_task", capability="lookup", replyTo="prior")
    old = lab.store.db.execute("SELECT seq,owner,id,peer,thread,body,state FROM events").fetchone()
    with legacy:
        legacy.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?)", tuple(old))
    legacy.close()
    for _ in range(2):
        upgraded = Store(path, lab.cfg)
        try:
            assert upgraded.pending("east") is None
            event = upgraded.read(A, caseId=ref["caseId"])["events"][0]
            assert event["delivery"] == "unknown"
            plan = upgraded.db.execute(
                """EXPLAIN QUERY PLAN SELECT id FROM tasks
                WHERE owner=? AND automatic!=0 AND status='ready' ORDER BY rowid LIMIT 1""",
                (B,),
            ).fetchone()
            assert "USING INDEX ready" in plan["detail"]
        finally:
            upgraded.db.close()
