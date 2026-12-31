"""Exercise real MCP stdio, local request correlation and durable inbox reads."""

import asyncio
import json

import pytest

from examples.demo import call, client
from link_node.__main__ import Node
from link_node.config import Runner, initialize
from link_node.contacts import connect_local
from link_node.local import local_server
from link_node.store import Store

A, B, C = "lab/a", "lab/b", "lab/c"
CODEX = {"threadId": "native-private"}
OPENCODE = {"ai.opencode/sessionID": "native-private"}


@pytest.fixture
def lab(tmp_path):
    home = tmp_path / "lab"
    initialize(home, "lab", ["a", "b", "c"])
    node = Node(home)
    connect_local(node, "a", "b")
    connect_local(node, "a", "c")
    node.cfg.agents["b"].contacts[A] = ["check"]
    yield node
    node.store.db.close()


async def invoke(ide, method, meta, **params):
    result = await ide.call_tool(method, params, meta=meta)
    assert not result.is_error, result.content
    return result.structured_content


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_stdio_tools_and_conversation_selection(lab, tmp_path, mode):
    async with local_server(lab.home, "lab", lab.serve_client):
        async with client(tmp_path, "lab", mode, agent="a") as ide:
            tools = {t.name: t.input_schema for t in (await ide.list_tools()).tools}
            assert tools.keys() == {
                "list_peers",
                "peer_status",
                "list_threads",
                "send",
                "wait_reply",
                "read_inbox",
                "download_file",
            }
            for schema in tools.values():
                assert not {"ctx", "clientSession"} & schema["properties"].keys()
            first = await invoke(ide, "send", CODEX, to=B, text="one", clientRequestId="id1")
            other = await invoke(ide, "send", OPENCODE, to=B, text="two")
            third = await invoke(ide, "send", {"threadId": "another"}, to=B, text="three")
            assert len({p["threadId"] for p in (first, other, third)}) == 3
            assert first == await invoke(
                ide, "send", CODEX, to=B, text="one", clientRequestId="id1"
            )
            assert (await invoke(ide, "send", CODEX, to=C, text="new peer"))["threadId"] != first[
                "threadId"
            ]
            assert "native-private" not in json.dumps(await call(ide, "read_inbox", peer=B))
            assert not lab.store.db.execute(
                "SELECT 1 FROM events WHERE body LIKE '%native-private%'"
            ).fetchone()
            bad = await ide.call_tool("send", {"to": B, "text": "ambiguous"})
            assert bad.is_error and "list_threads" in str(bad.content)
            bad = await ide.call_tool("send", {"to": "lab/unknown", "text": "no"})
            assert bad.is_error and "lab/a" in str(bad.content) and "list_peers" in str(bad.content)
            bad = await ide.call_tool("send", {"to": B, "text": "no", "replyTo": first["eventId"]})
            assert bad.is_error and "replyTo" in str(bad.content)
        # A new stdio process and SQLite connection, with another thread last active.
        lab.store.db.close()
        lab.store = Store(lab.home / "node.sqlite", lab.cfg)
        async with client(tmp_path, "lab", mode, agent="a") as ide:
            continued = await invoke(
                ide, "send", CODEX, to=B, text="four", work={"capability": "check"}
            )
            assert continued["threadId"] == first["threadId"]
            split = await invoke(ide, "send", CODEX, to=B, text="split", newThread=True)
            assert split["threadId"] != first["threadId"]
            assert (await invoke(ide, "send", CODEX, to=B, text="again"))["threadId"] == split[
                "threadId"
            ]
            assert (await invoke(ide, "send", OPENCODE, to=B, text="again"))["threadId"] == other[
                "threadId"
            ]
            choice = await call(ide, "send", to=B, text="selected", threadId=first["threadId"])
            assert choice["threadId"] == first["threadId"]


async def test_stdio_session_cursor_and_explicit_replay(lab, tmp_path):
    first = lab.store.send(B, A, "first", "message")
    lab.store.send(C, A, "second", "message")
    async with local_server(lab.home, "lab", lab.serve_client):
        async with client(tmp_path, "lab", agent="a") as ide:
            page = await invoke(ide, "read_inbox", CODEX, limit=1)
            assert page["autoCursor"] and page["more"] and page["events"][0]["text"] == "first"
            replay = await invoke(ide, "read_inbox", CODEX, cursor=0)
            assert not replay["autoCursor"] and len(replay["events"]) == 2
            history = await invoke(ide, "read_inbox", CODEX, threadId=first["threadId"])
            assert len(history["events"]) == 1 and not history["autoCursor"]
            assert not (await call(ide, "read_inbox"))["autoCursor"]
        lab.store.db.close()
        lab.store = Store(lab.home / "node.sqlite", lab.cfg)
        async with client(tmp_path, "lab", agent="a") as ide:
            page = await invoke(ide, "read_inbox", CODEX)
            assert [e["text"] for e in page["events"]] == ["second"]
            assert not (await invoke(ide, "read_inbox", CODEX))["events"]
            assert len((await invoke(ide, "read_inbox", OPENCODE))["events"]) == 2


async def test_stdio_question_answer_uses_original_handle(lab, tmp_path):
    async with (
        local_server(lab.home, "lab", lab.serve_client),
        client(tmp_path, "lab", agent="a") as ide,
    ):
        sent = await call(ide, "send", to=B, work={"capability": "check"}, text="verify")
        ref = sent["eventId"]
        job = lab.store.claim(B, ref, 1)
        lab.store.send(
            B,
            A,
            "progress",
            "message",
            threadId=sent["threadId"],
            caseId=sent["caseId"],
            replyTo=ref,
        )
        check = await call(ide, "wait_reply", eventId=ref, timeout=0)
        assert check["state"] == "running" and check["timedOut"]
        lab.store.finish(B, ref, job["claim"], "which?", "waiting")
        outcome = await call(ide, "wait_reply", eventId=ref)
        assert outcome["state"] == "input_required" and not outcome["timedOut"]
        question = outcome["reply"]["eventId"]
        answer = await call(ide, "send", to=B, text="second", replyTo=question)
        assert answer["threadId"] == sent["threadId"] and answer["caseId"] == sent["caseId"]
        assert (await call(ide, "wait_reply", eventId=ref, timeout=0))["timedOut"]
        job = lab.store.claim(B, ref, lab.store.task(B, ref)["version"])
        lab.store.finish(B, ref, job["claim"], "verified")
        done = await call(ide, "wait_reply", eventId=ref)
        assert done["state"] == "completed" and done["reply"]["text"] == "verified"
        events = (await call(ide, "read_inbox", caseId=sent["caseId"]))["events"]
        assert all("work" not in e and e["caseId"] == sent["caseId"] for e in events)
        assert (await call(ide, "wait_reply", eventId=ref, timeout=0)) == done
        for method in (
            "claim_task",
            "handoff_task",
            "cancel_task",
            "submit_result",
            "get_case",
        ):
            with pytest.raises(ValueError, match="unknown operation"):
                lab.call(lab.cfg.agents["a"].token, method, {})


async def test_wait_correlates_concurrent_sends_and_never_consumes(lab):
    token = lab.cfg.agents["a"].token
    sent = lab.store.send(A, B, "hello", "message")
    thread, ref = sent["threadId"], sent["eventId"]
    second = lab.store.send(A, B, "more", "message", threadId=thread)
    with pytest.raises(ValueError, match="unknown direct"):
        await lab.wait_reply(lab.cfg.agents["c"].token, ref, 0)
    for timeout in (-1, 61, True):
        with pytest.raises(ValueError, match="timeout"):
            await lab.wait_reply(token, ref, timeout)
    waiters = [asyncio.create_task(lab.wait_reply(token, ref, 3)) for _ in range(2)]
    await asyncio.sleep(0)
    lab.store.send(C, A, "wrong peer", "message", replyTo=ref, threadId=thread)
    lab.store.send(B, A, "wrong topic", "message", replyTo=ref, threadId="other")
    lab.store.send(B, A, "wrong case", "message", replyTo=ref, threadId=thread, caseId="other")
    lab.store.send(B, A, "second", "message", replyTo=second["eventId"], threadId=thread)
    assert (await lab.wait_reply(token, second["eventId"], 0))["reply"]["text"] == "second"
    assert (await lab.wait_reply(token, ref, 1))["timedOut"]
    assert all(not w.done() for w in waiters)
    lab.store.send(B, A, "first", "message", replyTo=ref, threadId=thread)
    results = await asyncio.gather(*waiters)
    assert all(r["state"] == "replied" and r["reply"]["text"] == "first" for r in results)
    assert results[0] == await lab.wait_reply(token, ref)
    assert len(lab.store.inbox(A, peer=B, threadId=thread)["events"]) == 5


async def test_running_failed_skipped_and_notifications(lab):
    agent = lab.cfg.agents["b"]
    agent.runner = Runner(kind="acp", argv=["unused"])
    agent.chatFrom = [A]
    token = lab.cfg.agents["a"].token
    for policy, expected in [("required", "failed"), ("optional", "skipped"), ("none", "notified")]:
        ref = lab.operate("a", "send", {"to": B, "text": "hello", "responsePolicy": policy})[
            "eventId"
        ]
        item = lab.store.next_chat(B)
        if policy == "none":
            assert item is None
        else:
            assert (await lab.wait_reply(token, ref, 0))["state"] == "running"
            with lab.store.db:
                lab.store.finish_chat(
                    item[0], None if policy == "optional" else "failure", failed=True
                )
        status = await lab.wait_reply(token, ref, 0)
        assert status["state"] == expected and not status["timedOut"]


def test_inbox_survives_reused_sequence_and_reports_task_change(lab):
    first = lab.store.send(A, B, "hello", "message")
    cursor = lab.store.inbox(B)["nextCursor"]
    lab.store.clear_thread(B, A, first["threadId"])
    lab.store.send(A, B, "second", "message")
    assert [e["text"] for e in lab.store.inbox(B, cursor)["events"]] == ["second"]
    ref = lab.store.send(A, B, "work", "request_task", capability="check")["eventId"]
    cursor = lab.store.inbox(B)["nextCursor"]
    lab.store.claim(B, ref, 1)
    changed = lab.store.inbox(B, cursor)
    assert changed["events"][0]["task"]["status"] == "running"
    assert changed["nextCursor"] > cursor


@pytest.mark.parametrize("action, expected", [("complete", "completed"), ("cancel", "canceled")])
async def test_receiver_management_owns_manual_outcomes(lab, action, expected):
    ref = lab.operate("a", "send", {"to": B, "text": "review", "work": {"capability": "check"}})
    request = {"name": "b", "taskId": ref["eventId"], "version": 1, "action": action, "text": "ok"}
    lab.management.owner_action("task", json.dumps(request).encode())
    status = await lab.wait_reply(lab.cfg.agents["a"].token, ref["eventId"], 0)
    assert status["state"] == expected and not status["timedOut"]


async def test_replies_and_attachments_survive_mcp_round_trip(lab, tmp_path):
    source, target = tmp_path / "source.txt", tmp_path / "received.txt"
    source.write_bytes(b"sample" * 9000)
    async with (
        local_server(lab.home, "lab", lab.serve_client),
        client(tmp_path, "lab", agent="a") as a,
        client(tmp_path, "lab", agent="b") as b,
    ):
        original = await call(a, "send", to=B, text="please attach the file")
        response = await call(
            b, "send", to=A, text="attached", files=[str(source)], replyTo=original["eventId"]
        )
        result = await call(a, "wait_reply", eventId=original["eventId"], timeout=0)
        assert result["state"] == "replied" and result["reply"]["eventId"] == response["eventId"]
        item = result["reply"]["attachments"][0]
        downloaded = await call(a, "download_file", attachment_id=item["id"], path=str(target))
        assert downloaded["attachment"]["sha256"] == item["sha256"]
        assert target.read_bytes() == source.read_bytes()
