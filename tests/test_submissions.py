"""Owner submissions exercise the real socket, task worker, MCP and device projection."""

import asyncio
import json
import os
import subprocess
import sys
from contextlib import asynccontextmanager

import pytest
from test_network import until
from test_project_work import PROJECT_CLIENT, live_opencode

from examples.demo import call, client
from link_node import development, owner_cli
from link_node.__main__ import Node
from link_node.config import Runner, initialize
from link_node.project_common import Entry
from link_node.project_registry import PROVIDERS


def test_scheduling_help_works_without_contacting_a_node(tmp_path):
    home = tmp_path / "no node"
    result = subprocess.run(
        [sys.executable, "-m", "link_mcp", "--owner", home, "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert not home.exists()
    for text in (
        "clientRequestId",
        "threadId",
        "wait_reply",
        "link-<agent>-<job>",
        "systemd --user",
        "Task Scheduler",
        "launchd",
        "personal inbox",
    ):
        assert text in result.stdout


@asynccontextmanager
async def local_node(root, runner=None):
    home = root / "east"
    initialize(home, "east", ["bot", "other"], human="person")
    repo = root / "checkout"
    repo.mkdir()
    (repo / "check.py").write_text("assert 3 * 4 == 12")
    node = Node(home)
    runner = runner or Runner(kind="acp", argv=[sys.executable, "-c", PROJECT_CLIENT])
    runner.projectDirectory = str(repo.resolve())
    node.cfg.agents["bot"].runner = runner
    job = asyncio.create_task(node.run())
    try:
        await until(lambda: (home / "owner.key").exists())
        yield node
    finally:
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)


async def cli(path, tool, *, owner=True, error=None, **params):
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "link_mcp",
        *(["--owner"] if owner else []),
        str(path),
        tool,
        "-",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate(json.dumps(params).encode())
    if error:
        code, name = error
        assert not stdout and process.returncode == code, stderr
        assert json.loads(stderr)["error"]["code"] == name
        return
    assert process.returncode == 0, stderr
    return json.loads(stdout)


async def result(node, request, timeout=8):
    async def wait():
        while True:
            status = await owner_cli.call(
                node.home, "wait_reply", eventId=request["eventId"], timeout=10
            )
            if not status["timedOut"]:
                return status

    return await asyncio.wait_for(wait(), timeout + 1)


async def test_cli_requests_share_the_existing_task_and_resume_path(tmp_path):
    async with local_node(tmp_path) as node:
        args = {"to": "bot", "clientRequestId": "run-72", "work": {}}
        item = await cli(node.home, "send", **args, text="investigate")
        assert item["recipients"] == ["east/bot"]
        assert item == await cli(node.home, "send", **args, text="investigate")
        assert node.store.db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1
        assert (await result(node, item))["reply"]["verification"].endswith("session/new")
        status = await cli(node.home, "wait_reply", eventId=item["eventId"])
        assert status["state"] == "completed" and status["outcome"] == "verified"
        thread = item["threadId"]
        listing = await cli(node.home, "list_threads", peer="bot")
        assert [t["threadId"] for t in listing["threads"]] == [thread]
        second = await cli(node.home, "send", to="bot", threadId=thread, work={}, text="recheck")
        assert second["caseId"] != item["caseId"] and second["threadId"] == thread
        assert (await result(node, second))["reply"]["verification"].endswith("session/load")
        fresh = await cli(node.home, "send", to="bot", work={}, text="independent")
        assert fresh["threadId"] != thread
        assert (await result(node, fresh))["reply"]["verification"].endswith("session/new")
        alerts = {}
        node.store.device_changed_peers("east/person", alerts=alerts)
        assert [a["caseId"] for a in alerts.values()] == [
            r["caseId"] for r in (item, second, fresh)
        ]
        assert all(a["kind"] == "result" for a in alerts.values())


async def test_cli_and_mcp_share_results_but_do_not_share_an_identity(tmp_path):
    async with local_node(tmp_path) as node, client(tmp_path, "east", agent="other") as agent:
        node.cfg.agents["other"].contacts["east/bot"] = []
        node.cfg.agents["bot"].contacts["east/other"] = []
        key = "ci-42-attempt-1"
        local = await cli(node.home, "send", to="bot", clientRequestId=key, work={}, text="inspect")
        params = {"to": "east/bot", "text": "inspect", "work": {}, "clientRequestId": key}
        peer = await call(agent, "send", **params)
        assert peer == await call(agent, "send", **params)
        assert local["clientRequestId"] == key == peer["clientRequestId"]
        assert local["eventId"] != peer["eventId"]
        assert node.store.db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 2

        await cli(node.home, "wait_reply", eventId=peer["eventId"], error=(3, "rejected"))
        denied = await agent.call_tool("wait_reply", {"eventId": local["eventId"], "timeout": 0})
        assert denied.is_error
        remote = await call(agent, "wait_reply", eventId=peer["eventId"], timeout=10)
        assert remote["timedOut"] is False
        own = await cli(node.home, "wait_reply", eventId=local["eventId"])
        assert own["timedOut"] is False
        for receipt, status in ((local, own), (peer, remote)):
            assert status["delivery"] == "delivered" and status["state"] == "completed"
            assert status["outcome"] == "verified" and status["reply"]["verification"]
            assert status["reply"]["replyTo"] == receipt["eventId"] == status["eventId"]
            assert all(status[k] == receipt[k] for k in ("caseId", "threadId"))


async def test_cli_distinguishes_command_failure_from_blocked_work(tmp_path):
    async with local_node(tmp_path) as node:
        args = {"to": "bot", "clientRequestId": "job-42", "work": {}}
        original = await cli(node.home, "send", **args, text="blocked-fixture")
        await cli(node.home, "send", **args, text="changed instructions", error=(4, "conflict"))
        assert (await result(node, original))["state"] == "blocked"
        snapshot = await cli(node.home, "wait_reply", eventId=original["eventId"])
        assert snapshot["state"] == "blocked" and snapshot["reply"]["text"]
        assert "outcome" not in snapshot
        assert original == await cli(node.home, "send", **args, text="blocked-fixture")
        assert node.store.db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1


async def test_same_profile_reuses_tools_receipts_and_file_uploads_across_transports(tmp_path):
    async with local_node(tmp_path) as node, client(tmp_path, "east") as ide:
        profile = node.home / "mcp-bot.json"
        tools = await cli(profile, "tools", owner=False)
        assert {t["name"] for t in tools} == {t.name for t in (await ide.list_tools()).tools}
        assert await cli(profile, "list_peers", owner=False) == await call(ide, "list_peers")
        data = tmp_path / "sample.txt"
        data.write_bytes(b"content" * 18000)
        args = {
            "to": "east/person",
            "text": "report",
            "clientRequestId": "file-run-1",
            "files": [str(data)],
            "responsePolicy": "none",
        }
        first = await ide.call_tool("send", args, meta={"threadId": "private-ide-session"})
        assert not first.is_error
        receipt = first.structured_content
        assert await cli(profile, "send", owner=False, **args) == receipt
        assert node.store.db.execute("SELECT count(*) FROM attachments").fetchone()[0] == 1
        check = {"eventId": receipt["eventId"], "timeout": 0}
        assert await cli(profile, "wait_reply", owner=False, **check) == await call(
            ide, "wait_reply", **check
        )
        assert len(node.store.read("east/person")["events"]) == 1
        data.write_bytes(b"altered" * 18000)
        changed = await ide.call_tool("send", args)
        assert changed.is_error and len(node.store.read("east/person")["events"]) == 1


async def test_owner_tools_are_constrained_and_unknown_calls_stay_local(tmp_path):
    async with local_node(tmp_path) as node:
        tools = await cli(node.home, "tools")
        assert {t["name"] for t in tools} == {"list_peers", "send", "list_threads", "wait_reply"}
        peers = await cli(node.home, "list_peers")
        assert [p["address"] for p in peers["peers"]] == ["east/bot"]
        await cli(node.home, "send", to="west/bot", text="no", work={}, error=(3, "rejected"))
        await cli(node.home, "send", to="bot", text="no", error=(2, "invalid"))
        await cli(node.home, "device-revoke", error=(2, "invalid"))
        await cli(node.home, "wait_reply", eventId="absent", timeout=61, error=(2, "invalid"))
        assert not node.store.db.execute("SELECT 1 FROM events").fetchone()


async def test_cli_agent_and_ide_can_finish_each_others_workflow(tmp_path):
    async with local_node(tmp_path) as node, client(tmp_path, "east", agent="other") as ide:
        profile = node.home / "mcp-other.json"
        node.cfg.agents["other"].contacts["east/bot"] = []
        node.cfg.agents["bot"].contacts["east/other"] = []
        job = await cli(profile, "send", owner=False, to="east/bot", text="inspect", work={})
        finished = await call(ide, "wait_reply", eventId=job["eventId"], timeout=10)
        assert finished["outcome"] == "verified"
        follow_up = await call(
            ide, "send", to="east/bot", text="check again", work={}, threadId=job["threadId"]
        )
        done = await cli(profile, "wait_reply", owner=False, eventId=follow_up["eventId"])
        assert done["reply"]["verification"].endswith("session/load")
        assert done["threadId"] == job["threadId"]


async def test_submission_authority_and_retries(tmp_path):
    async with local_node(tmp_path) as node:
        request = {"to": "bot", "text": "check", "clientRequestId": "job", "work": {}}
        for op in ("submit", "sessions", "result"):
            with pytest.raises(ValueError):
                node.call(node.cfg.agents["bot"].token, op, request)
        with pytest.raises(ValueError, match="capability"):
            node.operate("person", "send", {"to": "east/bot", "text": "review", "work": {}})
        assert not node.store.db.execute("SELECT 1 FROM events").fetchone()
        a, b = await asyncio.gather(
            *[owner_cli.call(node.home, "send", **request) for _ in range(2)]
        )
        assert a == b
        for change in (
            {"text": "different"},
            {"text": ""},
            {"work": {"ttl": 0}},
            {"work": {"ttl": 500}},
            {"threadId": "unknown"},
            {"to": "person"},
            {"to": "other"},
            {"to": "west/bot"},
            {"sessionId": "raw-id"},
            {"text": "x" * 8193},
            {"threadId": a["threadId"], "newThread": True},
            {"directory": str(tmp_path)},
            {"clientSession": "owner-submit"},
        ):
            with pytest.raises(ValueError):
                await owner_cli.call(node.home, "send", **(request | change))
        with pytest.raises(ValueError):
            await owner_cli.call(node.home, "wait_reply", eventId="unknown")
        with pytest.raises(ValueError, match="trusted"):
            await owner_cli.call(node.home, "list_threads", peer="bot", native=True)
        assert (await result(node, a))["state"] == "completed"
        assert node.store.db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1


async def test_mcp_notify_personal_inbox_only(tmp_path):
    async with local_node(tmp_path) as node, client(tmp_path, "east") as mcp:
        message = await call(mcp, "send", to="east/person", text="private", responsePolicy="none")
        assert (await call(mcp, "wait_reply", eventId=message["eventId"], timeout=0))[
            "state"
        ] == "notified"
        await call(mcp, "send", to="east/person", text="ordinary conversation")
        expected = {
            "kind": "message",
            "agent": "person",
            "peer": "east/bot",
            "eventId": message["eventId"],
        }
        alerts = {}
        node.store.device_changed_peers("east/person", alerts=alerts)
        assert list(alerts.values()) == [expected]
        alerts.clear()
        revision = node.store.device_revision("east/person")
        node.store.device_changed_peers("east/person", revision, alerts=alerts)
        node.operate(
            "person", "send", {"to": "east/bot", "text": "reply", "responsePolicy": "none"}
        )
        node.store.device_changed_peers("east/bot", alerts=alerts)
        assert not alerts and node.store.next_chat("east/bot") is None


@pytest.mark.parametrize("busy", ["idle", "running", "queued", "missing", "cancel"])
async def test_only_resume_an_idle_owned_ide_session(tmp_path, monkeypatch, busy):
    checking = asyncio.Event()

    class Provider:
        def __init__(self, grant):
            self.grant = grant

        @asynccontextmanager
        async def connect(self):
            yield self

        async def entries(self):
            yield Entry(str(tmp_path), "outside", "other project", 1)
            yield Entry(self.grant["directory"], "existing", "selected", 42)

        async def verify(self):
            assert self.grant["native"] == "existing"
            if busy == "cancel":
                checking.set()
                await asyncio.sleep(30)
            return "running" if busy == "running" else "idle"

        async def pending_inputs(self):
            return ([{"text": "queued"}] if busy == "queued" else []), []

    monkeypatch.setitem(PROVIDERS, "opencode", Provider)
    monkeypatch.setattr(development, "provider", lambda agent: "opencode")
    monkeypatch.setattr(development, "native_client", lambda *_: sys.executable)
    async with local_node(tmp_path) as node:
        listing = await owner_cli.call(node.home, "list_threads", peer="bot", native=True)
        (item,) = listing["threads"]
        assert item["title"] == "selected" and "existing" not in str(item)
        selected = "ide-" + "0" * 64 if busy == "missing" else item["threadId"]
        receipt = await owner_cli.call(
            node.home,
            "send",
            to="bot",
            text="check",
            threadId=selected,
            work={},
            clientRequestId="test",
        )
        if busy == "cancel":
            await asyncio.wait_for(checking.wait(), 5)
            progress = await cli(node.home, "wait_reply", eventId=receipt["eventId"], timeout=0)
            assert progress["timedOut"] and progress["state"] == "running"
            with pytest.raises(ValueError, match="活动任务"):
                node.store.clear_thread("east/person", "east/bot", receipt["threadId"])
            event = receipt["eventId"]
            task = node.store.task("east/bot", event)
            node.management.owner_action(
                "task",
                json.dumps(
                    {"name": "bot", "taskId": event, "version": task["version"], "action": "cancel"}
                ).encode(),
            )
            await until(lambda: event not in node.running)
        status = await result(node, receipt)
        if busy == "idle":
            assert status["reply"]["verification"].endswith("session/load")
            assert (
                node.store.db.execute("SELECT native_id FROM native_sessions").fetchone()[0]
                == "existing"
            )
        else:
            assert status["state"] == ("canceled" if busy == "cancel" else "blocked")
            assert not node.store.db.execute("SELECT 1 FROM native_sessions").fetchone()


@live_opencode
async def test_live_new_and_resume_from_bound_native_catalog(tmp_path):
    runner = Runner(kind="acp", adapter="opencode", executable=os.environ["LINK_TEST_OPENCODE_ACP"])
    async with local_node(tmp_path, runner) as node:
        first = await cli(
            node.home,
            "send",
            to="bot",
            work={},
            text="Do not use tools. Remember the code mint864. Reply with just mint864.",
        )
        first_result = await result(node, first, 150)
        assert first_result["state"] == "completed" and "mint864" in first_result["reply"]["text"]
        listing = await owner_cli.call(node.home, "list_threads", peer="bot", native=True)
        (item,) = listing["threads"]
        second = await cli(
            node.home,
            "send",
            to="bot",
            work={},
            threadId=item["threadId"],
            text="Do not use tools. Repeat only the code from my previous request.",
        )
        resumed = await result(node, second, 150)
        assert resumed["state"] == "completed" and "mint864" in resumed["reply"]["text"]
