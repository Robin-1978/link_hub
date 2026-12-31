import base64
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from link_node.__main__ import Node
from link_node.config import Agent, Config, LinkMcp, Runner, initialize
from link_node.delegation import mcp_servers
from link_node.local import require_private


@pytest.fixture
def turn(tmp_path):
    home = tmp_path / "node"
    initialize(home, "lab", ["a", "b", "c"])
    node = Node(home)
    agents = node.cfg.agents
    agents["a"].contacts = {"lab/b": []}
    agents["b"].contacts = {"lab/a": ["review"], "lab/c": []}
    agents["c"].contacts = {"lab/b": ["lookup"]}
    runner = agents["b"].runner = Runner(
        kind="acp",
        argv=["unused"],
        auto=["review"],
        linkMcp=LinkMcp(argv=[sys.executable, "-m", "link_mcp"], contacts={"lab/c": ["lookup"]}),
    )
    node.store.send("lab/a", "lab/b", "review", "request_task", capability="review")
    job = node.store.next_auto("lab/b")
    try:
        yield node, runner, job
    finally:
        node.store.db.close()


def test_grant_scope_and_revocation(turn):
    node, runner, job = turn
    with mcp_servers(node, job, runner, 30) as servers:
        (server,) = servers
        assert server["env"] == []
        path = Path(server["args"][-1])
        if sys.platform == "win32":
            require_private(path.parent)
        else:
            assert path.stat().st_mode & 0o777 == 0o600
        token = json.loads(path.read_text())["token"]
        assert token not in json.dumps(servers) and token != node.cfg.agents["b"].token
        assert job["claim"] not in path.read_text()
        assert node.call(token, "list_peers", {})["peers"] == [
            {"address": "lab/c", "allowedOutgoingTasks": ["lookup"]}
        ]
        for method, args in [
            ("cancel_task", {"taskId": job["taskId"], "expectedVersion": job["version"]}),
            ("claim_task", {}),
            ("get_case", {"caseId": job["request"]["caseId"]}),
            ("wait_reply", {"eventId": job["taskId"]}),
            ("send", {"to": "#team", "text": "no"}),
            ("send", {"to": "lab/a", "text": "no"}),
            ("send", {"to": "lab/c", "text": "no", "kind": "request_task"}),
            ("send", {"to": "lab/c", "text": "no", "replyTo": "unrelated"}),
            ("send", {"to": "lab/c", "text": "no", "work": {"capability": "publish"}}),
        ]:
            with pytest.raises(ValueError):
                node.call(token, method, args)
        assert not node.store.read("lab/c")["events"]
    assert not path.exists() and not node.turns
    with pytest.raises(ValueError, match="unauthorized"):
        node.call(token, "list_peers", {})


def test_background_evidence_is_opt_in_and_scoped(turn):
    node, runner, job = turn
    r = job["request"]
    scope = {"threadId": r["threadId"], "caseId": r["caseId"]}
    node.store.send("lab/a", "lab/b", "ok", "evidence", **scope)
    node.store.send("lab/a", "lab/b", "chat", "message", **scope)
    node.store.send("lab/b", "lab/a", "outgoing", "evidence", **scope)
    node.store.send("lab/c", "lab/b", "other", "evidence", **scope)
    node.store.send("lab/a", "lab/b", "other", "evidence", **(scope | {"caseId": "x"}))
    node.store.send("lab/a", "lab/b", "other", "evidence", **(scope | {"threadId": "x"}))
    with mcp_servers(node, job, runner, 30):
        (token,) = node.turns
        page = node.call(token, "read_evidence", {})
        assert [e["text"] for e in page["events"]] == ["ok"]
        assert not node.call(token, "read_evidence", {"cursor": page["nextCursor"]})["events"]
        with pytest.raises(ValueError):
            node.call(token, "read_evidence", {"caseId": "x"})


def test_correlated_replies_and_no_forwarding_loop(turn):
    node, runner, job = turn
    r = job["request"]
    with mcp_servers(node, job, runner, 30):
        (token,) = node.turns
        args = {
            "to": "lab/c",
            "work": {"capability": "lookup"},
            "text": "code?",
            "threadId": "overwrite",
            "caseId": "overwrite",
            "sender": "lab/a",
        }
        sent = node.call(token, "send", args)
        assert sent["threadId"] == r["threadId"] and sent["caseId"] == r["caseId"]
        with pytest.raises(ValueError):
            node.call(token, "send", args)
        child = node.store.claim("lab/c", sent["eventId"], 1)
        assert child["request"]["replyTo"] == job["taskId"]
        assert child["request"]["expiresAt"] <= r["expiresAt"]
        with mcp_servers(node, child, runner, 30) as servers:
            assert not servers
        for peer, reply in [("lab/a", sent["eventId"]), ("lab/c", "unrelated")]:
            node.store.send(
                peer,
                "lab/b",
                "private",
                "message",
                threadId=r["threadId"],
                caseId=r["caseId"],
                replyTo=reply,
            )
        node.store.finish("lab/c", sent["eventId"], child["claim"], "checked")
        inbox = node.call(token, "read_inbox", {})
        assert [e["kind"] for e in inbox["events"]] == ["started", "result"]
        status = node.call(token, "wait_reply", {"eventId": sent["eventId"]})
        assert status["state"] == "completed" and status["reply"]["text"] == "checked"
        assert node.call(token, "read_inbox", {"cursor": inbox["nextCursor"]})["events"] == []
        assert [e["kind"] for e in node.store.read("lab/a")["events"]] == ["started"]


def test_turn_expiration_and_cancel(turn):
    node, runner, job = turn
    with mcp_servers(node, job, runner, 0):
        (token,) = node.turns
        with pytest.raises(ValueError, match="inactive"):
            node.call(token, "list_peers", {})
    with mcp_servers(node, job, runner, 30):
        (token,) = node.turns
        node.store.cancel("lab/b", job["taskId"], job["version"])
        with pytest.raises(ValueError, match="inactive"):
            node.call(token, "list_peers", {})


def test_message_budget_and_reply_to_question(turn):
    node, runner, job = turn
    with mcp_servers(node, job, runner, 30):
        (token,) = node.turns
        sub = node.call(
            token, "send", {"to": "lab/c", "work": {"capability": "lookup"}, "text": "verify"}
        )
        claim = node.store.claim("lab/c", sub["eventId"], 1)
        node.store.finish("lab/c", sub["eventId"], claim["claim"], "Which item?", status="waiting")
        status = node.call(token, "wait_reply", {"eventId": sub["eventId"]})
        assert status["state"] == "input_required"
        msg = {"to": "lab/c", "text": "item 2", "replyTo": status["reply"]["eventId"]}
        node.call(token, "send", msg)
        assert node.store.task("lab/c", sub["eventId"])["status"] == "ready"
        msg.pop("replyTo")
        for _ in range(6):
            node.call(token, "send", msg)
        with pytest.raises(ValueError, match="limit"):
            node.call(token, "send", msg)


def test_task_scope_can_upload_and_forward_attachments(turn):
    node, runner, job = turn
    data = b"delegated attachment"
    metadata = {
        "id": "turn-att-1",
        "name": "evidence.txt",
        "mime": "text/plain",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    with mcp_servers(node, job, runner, 30):
        (token,) = node.turns
        result = node.call(
            token,
            "upload_attachment",
            metadata
            | {
                "offset": 0,
                "data": base64.b64encode(data).decode(),
                "complete": True,
            },
        )
        assert result["complete"]
        sent = node.call(
            token,
            "send",
            {"to": "lab/c", "text": "evidence", "attachments": [metadata]},
        )
        event = node.store.read("lab/c")["events"][0]
        assert sent["eventId"] == event["eventId"]
        assert event["attachments"] == [metadata]


def test_missing_executable_fails_closed(turn):
    node, runner, job = turn
    runner.linkMcp.argv = ["/nonexistent/link_mcp"]
    with pytest.raises(ValueError, match="unavailable"), mcp_servers(node, job, runner, 30):
        pytest.fail("should not start the runner")
    assert not node.turns


def test_reject_non_acp_and_undeclared_contacts():
    access = LinkMcp(contacts={"lab/c": ["lookup"]})
    with pytest.raises(ValueError, match="ACP"):
        Runner(kind="json", argv=["program"], auto=["test"], linkMcp=access)
    runner = Runner(kind="acp", argv=["program"], auto=["test"], linkMcp=access)
    with pytest.raises(ValueError, match="registered contacts"):
        Config(nodeId="lab", agents={"b": Agent(token="x" * 32, runner=runner)})


def test_acp_mcp_demo():
    proc = subprocess.run(
        [sys.executable, "examples/demo.py", "--acp"],
        timeout=65,
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert "PASS: ACP → MCP delegation" in proc.stdout
