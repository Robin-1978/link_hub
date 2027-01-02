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


def test_submit_help_works_without_contacting_a_node(tmp_path):
    home = tmp_path / "no node"
    result = subprocess.run(
        [sys.executable, "-m", "link_node", "submit", home, "bot", "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert not home.exists()
    for text in (
        "--request-id",
        "--thread",
        "--session",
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


async def cli(home, operation, *args, text=""):
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "link_node",
        operation,
        str(home),
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate(text.encode())
    assert process.returncode == 0, stderr
    return json.loads(stdout)


async def result(node, request, timeout=8):
    event = request["eventId"]

    async def wait():
        while True:
            status = await owner_cli.call(node.home, "result", eventId=event)
            if status["state"] not in {"ready", "running", "delivered"}:
                return status
            await asyncio.sleep(0.1)

    return await asyncio.wait_for(wait(), timeout)


async def test_cli_requests_share_the_existing_task_and_resume_path(tmp_path):
    async with local_node(tmp_path) as node:
        args = ("bot", "--request-id", "run-72")
        item = await cli(node.home, "submit", *args, text="investigate")
        assert item["recipients"] == ["east/bot"]
        assert item == await cli(node.home, "submit", *args, "--text", "investigate")
        assert node.store.db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1
        assert (await result(node, item))["reply"]["verification"].endswith("session/new")
        status = await cli(node.home, "result", item["eventId"])
        assert status["state"] == "completed" and status["outcome"] == "verified"
        thread = item["threadId"]
        listing = await cli(node.home, "sessions", "bot")
        assert [t["threadId"] for t in listing["items"]] == [thread]
        second = await cli(node.home, "submit", "bot", "--thread", thread, text="recheck")
        assert second["caseId"] != item["caseId"] and second["threadId"] == thread
        assert (await result(node, second))["reply"]["verification"].endswith("session/load")
        fresh = await owner_cli.call(node.home, "submit", agent="bot", text="independent")
        assert fresh["threadId"] != thread
        assert (await result(node, fresh))["reply"]["verification"].endswith("session/new")
        alerts = {}
        node.store.device_changed_peers("east/person", alerts=alerts)
        assert [a["caseId"] for a in alerts.values()] == [
            r["caseId"] for r in (item, second, fresh)
        ]
        assert all(a["kind"] == "result" for a in alerts.values())


async def test_submission_authority_and_retries(tmp_path):
    async with local_node(tmp_path) as node:
        request = {"agent": "bot", "text": "check", "requestId": "job"}
        for op in ("submit", "sessions", "result"):
            with pytest.raises(ValueError):
                node.call(node.cfg.agents["bot"].token, op, request)
        with pytest.raises(ValueError, match="capability"):
            node.operate("person", "send", {"to": "east/bot", "text": "review", "work": {}})
        assert not node.store.db.execute("SELECT 1 FROM events").fetchone()
        a, b = await asyncio.gather(
            *[owner_cli.call(node.home, "submit", **request) for _ in range(2)]
        )
        assert a == b
        for change in (
            {"text": "different"},
            {"text": ""},
            {"ttl": 0},
            {"ttl": 500},
            {"threadId": "unknown"},
            {"agent": "person"},
            {"agent": "other"},
            {"agent": "west/bot"},
            {"sessionId": "raw-id"},
            {"text": "x" * 8193},
            {"threadId": a["threadId"], "sessionId": "0" * 64},
            {"directory": str(tmp_path)},
            {"clientSession": "owner-submit"},
        ):
            with pytest.raises(ValueError):
                await owner_cli.call(node.home, "submit", **(request | change))
        with pytest.raises(ValueError):
            await owner_cli.call(node.home, "result", eventId="unknown")
        with pytest.raises(ValueError, match="trusted"):
            await owner_cli.call(node.home, "sessions", agent="bot", native=True)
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
        listing = await owner_cli.call(node.home, "sessions", agent="bot", native=True)
        (item,) = listing["items"]
        assert item["title"] == "selected" and "existing" not in str(item)
        selected = "0" * 64 if busy == "missing" else item["id"]
        receipt = await owner_cli.call(
            node.home, "submit", agent="bot", text="check", sessionId=selected
        )
        if busy == "cancel":
            await asyncio.wait_for(checking.wait(), 5)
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
        first = await owner_cli.call(
            node.home,
            "submit",
            agent="bot",
            text="Do not use tools. Remember the code mint864. Reply with just mint864.",
        )
        first_result = await result(node, first, 150)
        assert first_result["state"] == "completed" and "mint864" in first_result["reply"]["text"]
        listing = await owner_cli.call(node.home, "sessions", agent="bot", native=True)
        (item,) = listing["items"]
        second = await owner_cli.call(
            node.home,
            "submit",
            agent="bot",
            sessionId=item["id"],
            text="Do not use tools. Repeat only the code from my previous request.",
        )
        resumed = await result(node, second, 150)
        assert resumed["state"] == "completed" and "mint864" in resumed["reply"]["text"]
