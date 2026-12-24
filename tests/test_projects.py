"""Native sessions are local opt-ins, scoped to an individual administrative binding."""

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from link_node import _protocol as rpc
from link_node import contacts, projects
from link_node.__main__ import Node
from link_node.config import Hub, initialize
from link_node.device_api import Session
from link_node.project_adapters import Codex, OpenCode
from link_node.project_requests import Prompt, codex_prompt, opencode_prompt
from test_devices import enable_chat_runner


@pytest.fixture
def machine(tmp_path):
    home = tmp_path / "east"
    initialize(
        home,
        "east",
        ["bot"],
        human="owner",
        hub=Hub(url="ws://127.0.0.1:8787/link", token="e" * 40),
    )
    enable_chat_runner(home)
    node = Node(home)
    with node.store.db as db:
        for name in ("phone", "other"):
            db.execute(
                "INSERT INTO devices(id,owner,owner_pin,certificate,slot,writable,created,admin) VALUES(?,'owner',X'01',?,?,1,1,1)",
                (name, name.encode(), name),
            )
    yield node
    node.store.db.close()


def test_only_new_contacts_get_chat_and_never_task_access(machine, tmp_path):
    machine.sync_links = lambda: None
    initialize(tmp_path / "west", "west", ["client"])
    pem = (tmp_path / "west/west.crt").read_text()
    agent = machine.cfg.agents["bot"]
    peer = "west/client"
    contacts.update(machine, "bot", peer, [], certificate=pem)
    assert peer in agent.chatFrom and agent.contacts[peer] == []
    contacts.update(machine, "bot", peer, ["review"], auto_reply=False)
    contacts.update(machine, "bot", peer, [], certificate=pem)
    assert peer not in agent.chatFrom and agent.contacts[peer] == ["review"]


@pytest.fixture
async def shared(machine, monkeypatch):
    calls = []

    class Fake:
        def __init__(self, grant):
            assert grant["native"] == "native123"

        @asynccontextmanager
        async def connect(self):
            yield self

        async def verify(self):
            return "running"

        async def read(self, state):
            return state, [("assistant", "new progress")]

        async def send(self, state, text, key, check):
            check()
            calls.append(text)
            if text == "uncertain":
                raise OSError()
            return "queued"

    monkeypatch.setitem(projects.PROVIDERS, "codex", Fake)
    db = machine.store.db
    params = dict(
        provider="codex",
        native="native123",
        title="My project",
        directory=str(machine.home),
        executable=sys.executable,
    )
    with pytest.raises(ValueError):
        await projects.local(db, "share-session", params)
    params["device"] = "phone"
    result = await projects.local(db, "share-session", params)
    assert await projects.local(db, "share-session", params) == result
    return result["id"], calls


def device(node, ident):
    return Session(
        node, node.store.db.execute("SELECT * FROM devices WHERE id=?", (ident,)).fetchone()
    )


@pytest.mark.parametrize("remove_binding", [False, True])
async def test_scope_receipts_and_revocation(machine, shared, remove_binding):
    share, calls = shared
    phone = device(machine, "phone")
    other = device(machine, "other")
    assert phone.version()[1]["admin"]["development"] == [
        dict(id=share, provider="codex", title="My project")
    ]
    assert "development" not in other.version()[1]["admin"]
    req = rpc.Request(
        jsonrpc="2.0",
        id="a",
        method="development.send",
        params=dict(share=share, text="work", clientRequestId="r"),
    )
    with pytest.raises(PermissionError):
        await other.dispatch(req)
    for _ in range(2):
        assert await phone.dispatch(req) == dict(state="queued")
    req.params["text"] = "uncertain"
    with pytest.raises(ValueError):
        await phone.dispatch(req)
    req.params["clientRequestId"] = "r2"
    for _ in range(2):
        assert await phone.dispatch(req) == dict(state="unknown")
    assert calls == ["work", "uncertain"]
    with machine.store.db as db:
        if remove_binding:
            db.execute("DELETE FROM devices WHERE id='phone'")
        else:
            await projects.local(db, "unshare-session", {"share": share})
        assert not db.execute("SELECT 1 FROM project_receipts").fetchone()
    with pytest.raises(PermissionError):
        await phone.dispatch(req)


async def test_phone_decides_once(machine, shared):
    share, calls = shared

    async def submit(value, check):
        check()
        calls.append(value)

    prompt = Prompt("run tests", submit)
    machine.requests.pending[share] = {1: prompt}
    snapshot = device(machine, "phone").version()[1]
    assert snapshot["admin"]["development"][0]["pending"] == prompt.data["id"]
    assert "run tests" not in json.dumps(snapshot)
    state = await projects.dispatch(machine, "phone", rpc.DevelopmentRead(share=share))
    assert state["prompt"] == prompt.data and state["state"] == "waiting"
    answer = rpc.DevelopmentReply(share=share, prompt=prompt.data["id"], decision="allowOnce")
    with pytest.raises(PermissionError):
        await projects.dispatch(machine, "other", answer)
    assert await projects.dispatch(machine, "phone", answer) == {"state": "accepted"}
    assert await projects.dispatch(machine, "phone", answer) == {"state": "unknown"}
    assert calls == [True] and not machine.requests.get(share)


async def test_codex_command_and_question_events():
    client = Codex(dict(native="native"))
    client.pending = {}
    out = []

    async def send(data):
        out.append(json.loads(data))

    client.ws = SimpleNamespace(send=send)
    event = dict(
        method="item/commandExecution/requestApproval",
        id=9,
        params=dict(threadId="native", turnId="turn", command="pytest", cwd="/project"),
    )
    client.event(event)
    first = client.pending[9]
    assert "pytest" in first.data["detail"] and "/project" in first.data["detail"]
    await first.submit(False, lambda: None)
    assert out.pop() == {"id": 9, "result": {"decision": "decline"}}
    client.event(dict(method="serverRequest/resolved", params=dict(threadId="native", requestId=9)))
    assert not client.pending
    event["params"]["additionalPermissions"] = {"network": True}
    assert not codex_prompt(client, event)
    question = dict(
        id="platform",
        question="Choose a platform",
        options=[dict(label="Linux", description="x86")],
    )
    ask = dict(
        id=10,
        method="item/tool/requestUserInput",
        params=dict(threadId="other", turnId="turn", questions=[question]),
    )
    client.event(ask)
    assert not client.pending
    ask["params"]["threadId"] = "native"
    client.event(ask)
    prompt = client.pending[10]
    reply = rpc.DevelopmentReply(
        share="s", prompt=prompt.data["id"], decision="answer", answers={"0": [0]}
    )
    await prompt.submit(prompt.validate(reply), lambda: None)
    assert out.pop()["result"] == {"answers": {"platform": {"answers": ["Linux"]}}}
    for bad in [[-1], [1], [0, 0], [True], "Linux", None]:
        reply.answers = {"0": bad}
        with pytest.raises(ValueError):
            prompt.validate(reply)
    client.event(dict(method="turn/completed", params=dict(threadId="native", turn={"id": "turn"})))
    assert not client.pending
    question["isSecret"] = True
    assert not codex_prompt(client, ask)


async def test_opencode_stale_decision_and_choice_mapping():
    client = OpenCode(dict(native="ses_123"))
    current = []
    out = []

    async def get(path):
        return current.copy()

    async def post(path, data):
        out.append((path, data))

    client.get = get
    client.post = post
    permission = dict(id="per_1", sessionID=client.ident, action="shell", resources=["test"])
    prompt = opencode_prompt(client, "permission", permission)
    with pytest.raises(ValueError):
        await prompt.submit(True, lambda: None)
    current.append(permission)
    await prompt.submit(True, lambda: None)
    assert out.pop() == (client.path + "/permission/per_1/reply", {"decision": "once"})
    item = dict(
        id="frm_1",
        sessionID=client.ident,
        title="Confirm",
        fields=[
            dict(type="boolean", key="ok"),
            dict(type="multiselect", key="targets", options=[dict(label="Phone", value="arm")]),
            dict(type="string", key="name"),
        ],
    )
    current.append(item)
    prompt = opencode_prompt(client, "form", item)
    reply = rpc.DevelopmentReply(
        share="s",
        prompt=prompt.data["id"],
        decision="answer",
        answers={"0": [1], "1": [0], "2": "hello"},
    )
    await prompt.submit(prompt.validate(reply), lambda: None)
    assert out.pop() == (
        client.path + "/form/frm_1/reply",
        {"answer": {"ok": False, "targets": ["arm"], "name": "hello"}},
    )
    item["fields"][-1]["hidden"] = True
    with pytest.raises(ValueError):
        opencode_prompt(client, "form", item)


async def test_codex_queue_does_not_steer_or_forward_old_history():
    client = Codex(dict(native="native", since=2000))
    calls = []

    async def rpc_call(method, **params):
        calls.append(method)
        return {
            "data": [
                dict(
                    startedAt=t,
                    items=[
                        dict(type="agentMessage", text=str(t)),
                        dict(type="reasoning", text="hidden"),
                    ],
                )
                for t in (2, 1)
            ]
        }

    client.rpc = rpc_call
    assert await client.read("running") == ("running", [("assistant", "2")])
    assert await client.send("running", "next", "id", lambda: None) == "queued"
    assert calls == ["thread/turns/list", "thread/queue/add"]


async def test_opencode_disconnect_before_submit(machine, shared):
    share, calls = shared

    async def submit(value, check):
        await asyncio.sleep(0)
        machine.requests.pending.clear()
        check()
        calls.append(value)

    prompt = Prompt("test", submit)
    machine.requests.pending[share] = {1: prompt}
    answer = rpc.DevelopmentReply(share=share, prompt=prompt.data["id"], decision="deny")
    assert await projects.dispatch(machine, "phone", answer) == {"state": "unknown"}
    assert not calls
