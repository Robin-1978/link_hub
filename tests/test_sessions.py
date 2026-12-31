"""Run a fresh adapter process per turn, with actual SQLite restarts and two wire endpoints."""

import asyncio
import base64
import hashlib
import json
import sys
import time

import pytest

from link_node.__main__ import Node
from link_node.config import Hub, Runner, initialize
from link_node.events import Event
from link_node.runners import worker
from link_node.store import Store
from link_node.transport import accept, accept_attachment, request

A, B = "east/agent", "west/agent"

# A local provider substitute keeps its private, opaque session ID and turn count
# inside the execution directory. It cannot continue from a Link thread ID.
ADAPTER = r"""
import json, sys, uuid
from pathlib import Path
mode = sys.argv[1]
state = Path("state")
sid, n = json.loads(state.read_text()) if state.exists() else (str(uuid.uuid4()), 0)
def emit(**event):
    print(json.dumps(event), flush=True)
def update(text):
    emit(method="session/update", params={"sessionId":sid,"update":{
        "sessionUpdate":"agent_message_chunk","content":{"type":"text","text":text}}})
if mode == "codex":
    assert "--ephemeral" not in sys.argv and "--last" not in sys.argv
    assert sys.argv[2:5] == ["exec","--json","--skip-git-repo-check"]
    assert sys.argv[5:] == (["resume", sid, "-"] if n else ["-"])
    prompt = sys.stdin.read()
    emit(type="thread.started", thread_id=sid)
else:
    assert json.loads(input())["method"] == "initialize"
    caps = {"loadSession":True} if mode != "fresh" else {}
    if mode == "resume":
        caps["sessionCapabilities"] = {"resume": {}}
    emit(id=1, result={"protocolVersion":1,"agentCapabilities":caps})
    setup = json.loads(input())
    servers = setup["params"]["mcpServers"]
    assert not servers or len(servers) == 1 and servers[0]["name"] == "link"
    if n:
        assert setup["method"] == "session/" + mode
        assert setup["params"]["sessionId"] == sid
        if Path("unavailable").exists():
            emit(id=2, error={"code":-32603, "message":"not found"})
            Path("retry").write_text(sys.stdin.read())
            sys.exit()
        if mode == "load":
            update("replayed text must never appear")
        emit(id=2, result=None)
    else:
        assert setup["method"] == "session/new"
        emit(id=2, result={"sessionId":sid})
    packet = json.loads(input())
    assert packet["method"] == "session/prompt" and packet["params"]["sessionId"] == sid
    prompt = packet["params"]["prompt"][0]["text"]
assert "direct Link conversation" not in prompt or (
    len(servers) == 1 and servers[0]["name"] == "link"
)
assert "history" not in prompt and "hidden-evidence" not in prompt and sid not in prompt
assert "prior-prompt" not in prompt or not n
state.write_text(json.dumps([sid,n+1]))
if mode == "codex":
    emit(type="item.completed",item={"type":"agent_message","text":str(n+1)})
    emit(type="turn.completed")
else:
    update(str(n+1))
    emit(id=3,result={"stopReason":"end_turn"})
"""


@pytest.fixture
def pair(tmp_path):
    nodes = []
    for name in ("east", "west"):
        home = tmp_path / name
        initialize(home, name, ["agent"], hub=Hub(url="wss://relay.example/link", token=name * 10))
        nodes.append(Node(home))
    east, west = nodes
    east.cfg.agents["agent"].contacts = {B: []}
    west.cfg.agents["agent"].contacts = {A: ["review", "other"]}
    try:
        yield east, west
    finally:
        for node in nodes:
            node.store.db.close()


def transfer(src, dst):
    while pending := src.store.pending(dst.cfg.nodeId):
        seq, event = pending
        wire = request(event)
        assert "result" in accept(dst.store, src.cfg.nodeId, wire)
        src.store.ack(seq, True)


async def test_remote_attachment_is_read_through_authenticated_peer(pair):
    east, west = pair
    data = b"peer attachment"
    metadata = {
        "id": "peer-att-1",
        "name": "peer.txt",
        "mime": "text/plain",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    east.store.attachments.stage(A, metadata, 0, data, complete=True)
    sent = east.operate("agent", "send", {"to": B, "text": "see this", "attachments": [metadata]})
    transfer(east, west)

    class Peer:
        async def call(self, method, params):
            packet = {"jsonrpc": "2.0", "id": "read", "method": method, "params": params}
            response = accept_attachment(east.store, "west", packet)
            assert "result" in response
            return response["result"]

    west.peer_calls["east"] = Peer()
    result = await west.read_attachment(B, metadata["id"], 0, 64)
    assert base64.b64decode(result["data"]) == data
    assert result["attachment"] == metadata
    assert west.store.read(B, caseId=None)["events"][0]["eventId"] == sent["eventId"]


def restart(node):
    node.store.db.close()
    node.store = Store(node.home / "node.sqlite", node.cfg)


def configure(node, mode):
    node.cfg.agents["agent"].runner = Runner(
        kind="codex" if mode == "codex" else "acp",
        argv=[sys.executable, "-c", ADAPTER, mode],
        auto=["review", "other"],
    )


async def run(pair, text="next", *, expected="1", skill="review", **opts):
    east, west = pair
    sent = east.operate("agent", "send", dict(to=B, text=text, work={"capability": skill}, **opts))
    east.store.send(
        A, B, "hidden-evidence", "evidence", threadId=sent["threadId"], caseId=sent["caseId"]
    )
    transfer(east, west)
    task = asyncio.create_task(worker(west, "agent", west.cfg.agents["agent"].runner))
    try:

        async def wait():
            while west.store.task(B, sent["eventId"])["status"] in ("ready", "running"):
                await asyncio.sleep(0.02)

        await asyncio.wait_for(wait(), 10)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    transfer(west, east)
    result = east.store.read(A, caseId=sent["caseId"])["events"][-1]
    assert result["threadId"] == sent["threadId"]
    if expected is None:
        assert result["kind"] == "blocked"
    else:
        assert result["kind"] == "result" and result["text"] == expected
    return sent["threadId"]


@pytest.mark.parametrize("mode", ["resume", "load", "codex", "fresh"])
async def test_native_session_round_trip_and_restart(pair, mode):
    east, west = pair
    configure(west, mode)
    first = await run(pair, "prior-prompt")
    restart(west)
    second = await run(pair, expected="1" if mode == "fresh" else "2")
    assert first == second
    other = await run(pair, newThread=True)
    assert other != first
    await run(pair, threadId=first, expected="1" if mode == "fresh" else "3")
    for node, peer in [(east, B), (west, A)]:
        page = node.operate("agent", "list_threads", {"peer": peer})
        assert [t["threadId"] for t in page["threads"]] == [first, other]
    rows = west.store.db.execute("SELECT native_id FROM native_sessions").fetchall()
    assert len(rows) == (0 if mode == "fresh" else 2)
    for row in rows:
        for node in pair:
            assert not node.store.db.execute(
                "SELECT 1 FROM events WHERE instr(body,?)", (row["native_id"],)
            ).fetchone()
    assert not east.store.db.execute("SELECT 1 FROM native_sessions").fetchone()


async def test_revocation_and_runner_changes_invalidate_old_context(pair):
    _, west = pair
    configure(west, "resume")
    thread = await run(pair)
    await run(pair, threadId=thread, skill="other")
    await run(pair, threadId=thread, expected="2")
    agent = west.cfg.agents["agent"]
    agent.contacts[A] = []
    restart(west)
    assert not west.store.db.execute("SELECT 1 FROM native_sessions").fetchone()
    agent.contacts[A] = ["review", "other"]
    await run(pair, threadId=thread)
    configure(west, "load")
    restart(west)
    await run(pair, threadId=thread)


async def test_failed_restore_does_not_repeat_a_prompt(pair):
    _, west = pair
    configure(west, "resume")
    await run(pair)
    (state,) = (west.home / "work").rglob("state")
    state.with_name("unavailable").touch()
    await run(pair, expected=None)
    assert json.loads(state.read_text())[1] == 1
    await run(pair, newThread=True)


@pytest.mark.parametrize("mode", ["resume", "load", "codex"])
async def test_direct_chat_is_opt_in_threaded_and_loop_free(pair, mode):
    east, west = pair
    for node, peer in [(east, B), (west, A)]:
        configure(node, mode)
        node.cfg.agents["agent"].contacts[peer] = []
        node.cfg.agents["agent"].chatFrom = [peer]

    async def turn(expected, **options):
        sent = east.operate("agent", "send", dict(to=B, text="hello", **options))
        transfer(east, west)
        original = west.store.recent(B, A)[-1]
        assert original["eventId"] == sent["eventId"]
        # A duplicate delivery must not start a second turn.
        row = west.store.db.execute(
            "SELECT body FROM events WHERE owner=? AND id=?", (B, sent["eventId"])
        ).fetchone()
        west.store.receive(Event.model_validate_json(row[0]))
        task = asyncio.create_task(worker(west, "agent", west.cfg.agents["agent"].runner))
        try:

            async def wait():
                while not any(
                    event["kind"] == "message" and event.get("replyTo") == sent["eventId"]
                    for event in west.store.recent(B, A)
                ):
                    await asyncio.sleep(0.02)

            await asyncio.wait_for(wait(), 10)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        transfer(west, east)
        history = east.store.recent(A, B)
        assert any(event["kind"] == "started" for event in history)
        reply = [
            event
            for event in history
            if event["kind"] == "message" and event.get("replyTo") == sent["eventId"]
        ][-1]
        assert reply["text"] == expected
        assert reply["kind"] == "message" and reply["threadId"] == sent["threadId"]
        assert reply["replyTo"] == sent["eventId"]
        assert west.store.next_chat(B) is None and east.store.next_chat(A) is None
        assert not west.store.db.execute("select 1 from tasks").fetchone()
        return sent["threadId"]

    thread = await turn("1")
    restart(west)
    await turn("2", threadId=thread)
    await turn("1", newThread=True)
    await turn("3", threadId=thread)
    with pytest.raises(ValueError):
        west.store.receive(
            Event(
                kind="request_task",
                text="run",
                sender=A,
                to=B,
                capability="review",
                caseId="x",
                expiresAt=int(time.time()) + 30,
            )
        )


def test_chat_accepts_conversational_kinds_and_rechecks_grants(pair):
    east, west = pair
    configure(west, "resume")
    agent = west.cfg.agents["agent"]

    def send(**opts):
        event = east.store.send(A, B, "hi", opts.pop("kind", "message"), **opts)
        transfer(east, west)
        return event

    agent.chatFrom = [A]

    def consume(kind):
        send(kind=kind)
        seq, item = west.store.next_chat(B)
        assert item.kind == kind
        with west.store.db:
            assert west.store.finish_chat(seq, "ok")
        transfer(west, east)

    for kind in ("message", "question", "proposal", "evidence"):
        consume(kind)

    first = send()
    seq, item = west.store.next_chat(B)
    assert item.kind == "message"
    with west.store.db:
        assert west.store.finish_chat(seq, "ok")
    transfer(west, east)
    send(caseId="incident")
    send(replyTo=first["eventId"])
    assert west.store.next_chat(B) is None
    agent.runner.onRequest = False
    send()
    assert west.store.next_chat(B) is None
    agent.runner.onRequest = True
    send()
    agent.chatFrom = []
    assert west.store.next_chat(B) is None
    agent.chatFrom = [A]
    send()
    seq, _ = west.store.next_chat(B)
    agent.chatFrom = []
    with west.store.db:
        west.store.finish_chat(seq, "must not be sent")
    transfer(west, east)
    assert not west.store.pending("east")


def test_chat_interrupted_replied_once_without_reexecution(pair):
    east, west = pair
    configure(west, "resume")
    west.cfg.agents["agent"].chatFrom = [A]
    message = east.operate("agent", "send", {"to": B, "text": "hello"})
    transfer(east, west)
    restart(west)
    assert west.store.next_chat(B)
    restart(west)
    restart(west)
    assert west.store.next_chat(B) is None
    transfer(west, east)
    history = east.store.recent(A, B)
    assert len(history) == 3
    assert history[-1]["replyTo"] == message["eventId"]
    assert history[-1]["kind"] == "blocked"
    assert history[-1]["work"]["state"] == "failed"
    assert east.store.reply_status(A, message["eventId"])["state"] == "failed"


@pytest.mark.parametrize("mode", ["resume", "load", "codex"])
async def test_discuss_delegate_follow_up_in_one_native_session(pair, mode):
    east, west = pair
    configure(west, mode)
    agent = west.cfg.agents["agent"]
    agent.chatFrom = [A]
    token = east.cfg.agents["agent"].token

    async def execute(*sent):
        transfer(east, west)
        task = asyncio.create_task(worker(west, "agent", agent.runner))
        try:

            async def collect():
                while True:
                    transfer(west, east)
                    results = [await east.wait_reply(token, s["eventId"], 0) for s in sent]
                    if all(not result["timedOut"] for result in results):
                        return [result["reply"]["text"] for result in results]
                    await asyncio.sleep(0.02)

            return await asyncio.wait_for(collect(), 8)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    # The worker must not prioritize a later task over the earlier discussion.
    params = {"to": B, "text": "discuss", "clientSession": "a" * 64}
    first = east.call(token, "send", params)
    work = east.call(token, "send", params | {"work": {"capability": "review"}, "text": "check"})
    assert first["threadId"] == work["threadId"]
    assert await execute(first, work) == ["1", "2"]
    restart(west)
    restart(east)
    assert (await east.wait_reply(token, work["eventId"], 0))["state"] == "completed"
    follow = east.call(token, "send", params | {"text": "follow"})
    assert follow["threadId"] == first["threadId"]
    assert await execute(follow) == ["3"]
    assert await execute(east.call(token, "send", params | {"newThread": True})) == ["1"]
    assert await execute(east.call(token, "send", params | {"threadId": first["threadId"]})) == [
        "4"
    ]


async def test_inbox_cursor_tracks_receipt_and_revocation(pair):
    east, west = pair
    token = east.cfg.agents["agent"].token
    sent = east.call(token, "send", {"to": B, "text": "one", "responsePolicy": "none"})
    queued = east.call(token, "read_inbox", {"peer": B})
    assert queued["events"][0]["delivery"] == "queued"
    waiting = asyncio.create_task(east.wait_reply(token, sent["eventId"], 2))
    await asyncio.sleep(0)
    transfer(east, west)
    assert (await waiting)["state"] == "notified"
    updated = east.call(token, "read_inbox", {"peer": B, "cursor": queued["nextCursor"]})
    assert updated["events"][0]["eventId"] == sent["eventId"]
    assert updated["events"][0]["delivery"] == "delivered"
    assert updated["nextCursor"] > queued["nextCursor"]
    ref = east.call(token, "send", {"to": B, "text": "two"})["eventId"]
    waiting = asyncio.create_task(east.wait_reply(token, ref, 2))
    await asyncio.sleep(0)
    east.cfg.agents["agent"].contacts.clear()
    east.store.changed.set()
    with pytest.raises(ValueError, match="unknown direct"):
        await waiting


async def test_approval_progress_question_and_reconnect_use_one_request(pair):
    east, west = pair
    west.cfg.agents["agent"].project = "receiver"
    token = east.cfg.agents["agent"].token
    ref = east.call(
        token, "send", {"to": B, "text": "verify", "work": {}, "clientSession": "c" * 64}
    )
    event = ref["eventId"]
    transfer(east, west)
    transfer(west, east)
    assert (await east.wait_reply(token, event, 0))["state"] == "waiting_approval"
    (grant,) = west.store.collaborations.list()
    west.store.collaborations.decide(grant["id"], "approve")
    transfer(west, east)
    restart(east)
    assert (await east.wait_reply(token, event, 0))["state"] == "ready"
    job = west.store.claim(B, event, west.store.task(B, event)["version"])
    transfer(west, east)
    assert (await east.wait_reply(token, event, 0))["state"] == "running"
    west.store.finish(B, event, job["claim"], "which branch?", status="waiting")
    transfer(west, east)
    outcome = await east.wait_reply(token, event, 0)
    assert outcome["state"] == "input_required"
    east.call(
        token,
        "send",
        {
            "to": B,
            "replyTo": outcome["reply"]["eventId"],
            "text": "main",
            "clientSession": "c" * 64,
        },
    )
    transfer(east, west)
    job = west.store.claim(B, event, west.store.task(B, event)["version"])
    west.store.finish(B, event, job["claim"], "verified")
    transfer(west, east)
    done = await east.wait_reply(token, event, 0)
    assert done["state"] == "completed" and done["reply"]["text"] == "verified"
    assert len([e for e in west.store.recent(B, A) if e["kind"] == "request_task"]) == 1


def test_pending_file_survives_capacity_pressure_and_manual_cleanup(pair, monkeypatch):
    from link_node import attachment_store

    east, west = pair
    monkeypatch.setattr(attachment_store, "MAX_STORAGE", 10)
    data = b"1234567"
    meta = {
        "id": "first",
        "name": "first.txt",
        "size": len(data),
        "mime": "text/plain",
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    files = east.store.attachments
    files.stage(A, meta, 0, data, complete=True)
    east.store.send(A, B, "see file", "message", attachments=[meta])
    with pytest.raises(attachment_store.AttachmentCapacityError):
        files.stage(A, meta | {"id": "second"}, 0, data, complete=True)
    assert files.purge_local()["removed"] == 0
    assert files.read_local(A, "first")["data"] == data
    transfer(east, west)
    assert files.read_for_peer("west", "first", 0, 20)["data"] == data
    files.stage(A, meta | {"id": "second"}, 0, data, complete=True)
    assert files.row(A, "first")["state"] == "evicted"
