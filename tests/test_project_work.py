"""End-to-end project work with a WSS Hub, offline ACP and opt-in live OpenCode."""

import asyncio
import json
import os
import secrets
import sys
from contextlib import asynccontextmanager

import pytest
import test_devices as phone
import test_network
from test_network import start, until

from examples.demo import call, client
from link_hub.__main__ import Relay
from link_node import development, owner_cli
from link_node.__main__ import Node
from link_node.config import Agent, Config, Direct, Hub, LinkMcp, Runner, initialize
from link_node.device_api import Session
from link_node.events import Event
from link_node.runners import task_outcome

homes = test_network.homes

# Execute a real check against a file in the receiver's checkout. Expect the next
# turn to resume even though the original adapter process has already exited.
PROJECT_CLIENT = r"""
import json, pathlib, sys
def emit(**values): print(json.dumps(values),flush=True)
read=lambda: json.loads(input())
emit(id=read()['id'],result={'protocolVersion':1,'agentCapabilities':{'loadSession':True}})
q=read()
repo=pathlib.Path.cwd()
assert repo==pathlib.Path(q['params']['cwd'])
sid=q['params'].get('sessionId','test-branch')
emit(id=q['id'],result={'sessionId':sid})
prompt=read()
text=prompt['params']['prompt'][0]['text']
if 'missing-fixture' in text:
 answer='No tests were run.'
elif 'blocked-fixture' in text:
 answer='LINK_RESULT '+json.dumps({'blocked':'The build input is missing.'})
elif 'chat-fixture' in text:
 assert not (repo/'check.py').exists()
 answer='chat is separate'
else:
 exec((repo/'check.py').read_text(),{})
 proof='check.py passed via '+q['method']
 answer='LINK_RESULT '+json.dumps({'text':'Test finished','verification':proof})
emit(method='session/update',params={'sessionId':sid,'update':{'sessionUpdate':'agent_message_chunk',
 'content':{'type':'text','text':answer}}})
emit(id=prompt['id'],result={'stopReason':'end_turn'})
"""


@asynccontextmanager
async def project_nodes(homes, runner, *, lead=None, relay=None):
    repo = homes / "checkout"
    repo.mkdir()
    (repo / "check.py").write_text("assert 3 * 4 == 12")
    async with start(homes, relay=relay) as server:
        port = server.sockets[0].getsockname()[1]
        for name, peer in (("east", "west"), ("west", "east")):
            path = homes / name / "node.json"
            cfg = Config.model_validate_json(path.read_text())
            cfg.hub = Hub(
                url=f"wss://localhost:{port}/link",
                token=name * 10,
                ca=str(homes / "localhost/localhost.crt"),
            )
            cfg.direct = Direct(peers=[])
            agent = cfg.agents["user"]
            agent.contacts = {peer + "/user": ["project"] if lead else []}
            if name == "west":
                agent.runner = runner
                agent.workspace = str(homes)
                agent.chatFrom = ["east/user"]
            elif lead:
                agent.runner = lead
                agent.project = "design"
                agent.contacts["east/source"] = ["project"]
                cfg.agents["source"] = Agent(
                    token=secrets.token_urlsafe(32), human=True, contacts={"east/user": []}
                )
            path.write_text(cfg.model_dump_json())
        east, west = Node(homes / "east"), Node(homes / "west")
        jobs = [asyncio.create_task(n.run(0 if lead and n is east else None)) for n in (east, west)]
        try:
            await until(lambda: "west" in east.online and "east" in west.online)
            await owner_cli.call(west.home, "bind-project", name="user", directory=str(repo))
            assert west.cfg.agents["user"].workspace == str(homes)
            yield east, west, repo
        finally:
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)


async def test_two_nodes_bound_project_verification_and_review(homes):
    runner = Runner(kind="acp", argv=[sys.executable, "-c", PROJECT_CLIENT])
    async with project_nodes(homes, runner) as (east, west, repo):
        token = east.cfg.agents["user"].token

        def send(text, **extra):
            return east.call(token, "send", {"to": "west/user", "text": text, **extra})

        async def result(item):
            return await east.wait_reply(token, item["eventId"], timeout=10)

        first = send("test project", work={})
        await until(lambda: bool(west.store.collaborations.list()))
        with pytest.raises(ValueError):
            development.bind_project(west, "user", None)
        assert west.store.collaborations.list()[0]["project"] == repo.name
        grant = west.store.collaborations.list()[0]["id"]
        west.store.collaborations.decide(grant, "approve")
        answer = await result(first)
        assert answer["outcome"] == "verified"
        assert answer["reply"]["verification"] == "check.py passed via session/new"
        assert str(repo) not in json.dumps(answer)
        again = await result(send("repeat", threadId=first["threadId"], work={}))
        assert again["reply"]["verification"].endswith("session/load")
        assert (await result(send("chat-fixture", threadId=first["threadId"])))["reply"][
            "text"
        ] == "chat is separate"
        phone = Session(east, {"owner": "user", "writable": True, "admin": True})
        case = await phone.reply(
            {
                "jsonrpc": "2.0",
                "id": "read",
                "method": "case.get",
                "params": {"caseId": first["caseId"], "limit": 1},
            }
        )
        assert case["result"]["steps"][0]["verified"] is True
        assert len(case["result"]["events"]) == 1
        assert west.store.work_items("west/user", case_id=first["caseId"])[0][0]["verified"]
        unverified = await result(send("missing-fixture", work={}))
        assert unverified["outcome"] == "reported"
        assert "verification" not in unverified["reply"]
        failed = await result(send("blocked-fixture", work={}))
        assert failed["state"] == "blocked"
        assert failed["reply"]["text"] == "The build input is missing."
        repo.rename(homes / "moved")
        assert (await result(send("test missing directory", work={})))["state"] == "blocked"
        assert not repo.exists()


live_opencode = pytest.mark.skipif(
    not os.getenv("LINK_TEST_OPENCODE_ACP"), reason="requires an opt-in model account"
)


@live_opencode
async def test_live_opencode_via_link_mcp(homes):
    """Explicit local opt-in only. Each round consumes the configured model's quota."""
    runner = Runner(kind="acp", adapter="opencode", executable=os.environ["LINK_TEST_OPENCODE_ACP"])
    async with (
        project_nodes(homes, runner) as (_, west, repo),
        client(homes, "east", agent="user") as mcp,
    ):
        assert (await call(mcp, "list_peers"))["self"] == "east/user"
        thread = None
        sessions = set()
        for fail in (False, False, True):
            marker = ("FAIL-" if fail else "OK-") + secrets.token_hex(5)
            (repo / "check.py").write_text(
                "from pathlib import Path\n"
                f'with Path("runs.log").open("a") as f: f.write("{marker}\\n")\n'
                f'print("{marker}")\nraise SystemExit({int(fail)})\n'
            )
            text = (
                "Run exactly python3 check.py once in the current directory and no other actions. "
                "This is a disposable integration test. Do not read other directories, edit files or "
                "invoke MCP. Report the exact printed code in verification if it passes. If it exits "
                "nonzero return blocked with its exact printed code. Use the LINK_RESULT response "
                "format from the task instructions."
            )
            ref = await call(
                mcp,
                "send",
                to="west/user",
                text=text,
                work={},
                **({"threadId": thread} if thread else {}),
            )
            if not thread:
                await until(lambda: bool(west.store.collaborations.list()))
                west.store.collaborations.decide(
                    west.store.collaborations.list()[0]["id"], "approve"
                )
            thread = ref["threadId"]
            for _ in range(6):
                result = await call(mcp, "wait_reply", eventId=ref["eventId"], timeout=45)
                if not result["timedOut"]:
                    break
            assert not result["timedOut"]
            assert result["state"] == ("blocked" if fail else "completed")
            assert marker in result["reply"]["text" if fail else "verification"]
            assert (repo / "runs.log").read_text().splitlines().count(marker) == 1
            sessions.update(
                row[0] for row in west.store.db.execute("SELECT native_id FROM native_sessions")
            )
            assert len(sessions) == 1


@live_opencode
async def test_live_opencode_delegates_and_resumes(homes):
    """The lead must discover the input. Only the other checkout can produce the proof."""
    design = homes / "design"
    design.mkdir()
    tester = Runner(
        kind="acp",
        adapter="opencode",
        executable=os.environ["LINK_TEST_OPENCODE_ACP"],
        auto=["project"],
    )
    lead = tester.model_copy()
    lead.projectDirectory = str(design)
    lead.linkMcp = LinkMcp(
        contacts={"west/user": ["project"]}, argv=[sys.executable, "-m", "link_mcp"]
    )
    initialize(homes / "phone", "phone", ["unused"])
    relay = Relay({n: n * 10 for n in ("east", "west")}, [["east", "west"]])
    site = (relay, homes)
    async with project_nodes(homes, tester, lead=lead, relay=relay) as (east, west, repo):
        await until(lambda: (east.home / "console.url").exists())
        async with phone.client(east) as owner:
            ticket, route, _ = await phone.bind(site, east, owner, user="source", admin=True)
        sessions = {east: set(), west: set()}
        thread = None
        for turn in (1, 2):
            number = str(1000 + secrets.randbelow(9000))
            proof = "WEST-" + secrets.token_hex(6)
            (design / "spec.txt").write_text(f"Validation number: {number}\n")
            (repo / "check.py").write_text(
                "import sys\n"
                f"assert sys.argv[1:] == ['{number}']\n"
                f"with open('runs.log', 'a') as log: print('{proof}', file=log)\n"
                f"print('{proof}')\n"
            )
            text = (
                f"Isolated test, round {turn}. If this request has no subtasks, read only "
                "spec.txt in the current directory for the new number. Use the task-scoped "
                'link send tool once to west/user with work={"capability":"project"}. '
                "Send this task with NUMBER replaced: Run python3 check.py NUMBER once in the "
                "current directory and no other actions. Return exact stdout in LINK_RESULT "
                "verification if successful, blocked otherwise. Do not access other directories, "
                "edit files, contact other peers or use shell for messaging. If subtasks already "
                "exist, do not send again. Report the current WEST code in verification."
            )
            # Disconnect the real device transport after acceptance, before approval.
            params = {
                "to": "east/user",
                "work": {},
                "text": text,
                "clientRequestId": f"phone-{turn}",
            }
            if thread:
                params["threadId"] = thread
            async with phone.attach(site, ticket, route, "phone") as channel:
                ref = (await phone.call(channel, "message.send", **params))["result"]
            thread = ref["threadId"]
            for _ in range(1200):
                for grant in west.store.collaborations.list():
                    if not grant["approved"]:
                        assert turn == 1 and grant["sender"] == "east/user"
                        west.store.collaborations.decide(grant["id"], "approve")
                result = east.store.reply_status("east/source", ref["eventId"])
                if result["state"] in {"completed", "blocked", "rejected", "canceled"}:
                    break
                await asyncio.sleep(0.25)
            assert result["state"] == "completed"
            assert proof in json.dumps(result["reply"])
            async with phone.attach(site, ticket, route, "phone") as channel:
                # A repeated request after a lost receipt must not re-run the check.
                assert (await phone.call(channel, "message.send", **params))["result"] == ref
                case = (await phone.call(channel, "case.get", caseId=ref["caseId"]))["result"]
                replies = [
                    e
                    for e in case["events"]
                    if e.get("replyTo") == ref["eventId"] and e["work"]["type"] == "result"
                ]
                assert len(replies) == 1 and proof in json.dumps(replies[0])
                assert all(e["sender"] != "west/user" for e in case["events"])
            (child,) = east.store.children("east/user", ref["eventId"])
            assert proof in child["reply"]
            assert (repo / "runs.log").read_text().splitlines().count(proof) == 1
            steps, count = east.store.work_items("east/user", limit=50, case_id=ref["caseId"])
            assert count >= 2 and all(s["state"] == "completed" for s in steps)
            if result["outcome"] == "verified":
                assert json.loads(child["reply"]).get("verification")
            for node, ids in sessions.items():
                ids.update(
                    row[0] for row in node.store.db.execute("SELECT native_id FROM native_sessions")
                )
                assert len(ids) == 1


def test_result_requires_explicit_verification():
    assert task_outcome({"text": "success; check.py passed"}) == (
        "completed",
        "success; check.py passed",
        None,
    )
    assert task_outcome({"question": "which?"}) == ("waiting", "which?", None)
    assert task_outcome({"text": "ok", "verification": "check.py passed"})[-1] == "check.py passed"
    for kind in ("message", "result"):
        with pytest.raises(ValueError):
            Event(
                sender="east/user",
                to="west/user",
                text="done",
                kind=kind,
                replyTo="id",
                verification=" " if kind == "result" else "not a result",
            )
