"""Native sessions are local opt-ins, scoped to an individual administrative binding."""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from test_devices import enable_chat_runner

from link_node import _protocol as rpc
from link_node import contacts, development, projects
from link_node.__main__ import Node
from link_node.codex_adapter import Codex
from link_node.config import Hub, Runner, initialize
from link_node.device_api import Session
from link_node.opencode_adapter import OpenCode
from link_node.project_adapters import (
    ACPProject,
    codex_display,
)
from link_node.project_common import Entry, queued_details, queued_summaries
from link_node.project_requests import Prompt, codex_prompt, opencode_prompt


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


def test_pairing_preserves_existing_chat_and_named_automation_settings(machine, tmp_path):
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


def test_node_admin_binding_gets_native_sources_without_extra_phone_permission(
    machine, monkeypatch, tmp_path
):
    executable = tmp_path / "codex"
    executable.touch()
    machine.cfg.agents["bot"].runner = Runner(kind="acp", adapter="codex")
    monkeypatch.setattr(development, "native_client", lambda *_: str(executable))

    phone = device(machine, "phone")
    snapshot = phone.version()[1]

    assert snapshot["admin"]["developmentSources"]


async def settle(machine, share):
    if job := machine.requests.jobs.get(share):
        await asyncio.wait_for(asyncio.shield(job), 5)


def fake_acp(monkeypatch, calls=None):
    async def open_session(self, check, model=None, effort=None):
        check()

        async def reply(text, permission, update):
            if calls is not None:
                calls.append(text)
            return "end_turn", f"回答：{text}"

        self.client = SimpleNamespace(ident="acp-session", restore=True, prompt=reply)
        return True

    monkeypatch.setattr(ACPProject, "_open", open_session)


@pytest.mark.asyncio
async def test_generic_acp_client_has_a_persistent_work_projection(machine, monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    machine.cfg.agents["bot"].runner = Runner(kind="acp", adapter="claude")
    monkeypatch.setattr(development, "native_client", lambda *_: str(tmp_path / "claude-agent-acp"))

    fake_acp(monkeypatch)
    machine.management.owner_action(
        "enable-development",
        json.dumps({"device": "phone", "workspace": str(workspace)}).encode(),
    )
    phone = device(machine, "phone")
    source = phone.version()[1]["admin"]["developmentSources"][0]
    assert source["provider"] == "claude"

    async def run(method, **params):
        return await phone.dispatch(
            rpc.Request(
                jsonrpc="2.0",
                id="req",
                method="development." + method,
                params=dict(source=source["id"], **params),
            )
        )

    project = (await run("list"))["items"][0]["id"]
    opened = await run("create", project=project, text="检查服务", clientRequestId="acp-1")
    await settle(machine, opened["share"])
    page = await projects.dispatch(machine, "phone", rpc.DevelopmentRead(share=opened["share"]))
    assert [item["text"] for item in page["messages"]] == ["检查服务", "回答：检查服务"]
    await projects.dispatch(
        machine,
        "phone",
        rpc.DevelopmentSend(share=opened["share"], text="继续", clientRequestId="acp-2"),
    )
    await settle(machine, opened["share"])
    page = await projects.dispatch(machine, "phone", rpc.DevelopmentRead(share=opened["share"]))
    assert page["messages"][-1]["text"] == "回答：继续"


def test_codex_file_changes_keep_the_native_diff():
    entries = codex_display(
        {
            "type": "fileChange",
            "changes": [
                {
                    "path": "src/app.py",
                    "kind": {"type": "update"},
                    "diff": "@@ -1 +1 @@\n-old\n+new",
                }
            ],
        }
    )
    assert entries[0][0:2] == (
        "tool",
        "修改文件\nupdate · src/app.py\n@@ -1 +1 @@\n-old\n+new",
    )
    assert entries[0][2]["entryId"].startswith("codex:")
    assert entries[0][2]["kind"] == "file_change"
    assert entries[0][2]["changes"] == [
        {
            "path": "src/app.py",
            "changeKind": "update",
            "diff": "@@ -1 +1 @@\n-old\n+new",
        }
    ]


def test_native_queue_projection_is_bounded_and_hides_metadata():
    items = [
        {"id": "private-1", "input": [{"type": "text", "text": "运行测试"}]},
        {"id": "private-2", "payload": {"text": "检查日志"}},
        {"id": "private-3", "input": [{"type": "image", "url": "secret"}]},
    ]
    assert queued_summaries(items) == ["运行测试", "检查日志"]


def test_native_user_projection_keeps_request_id_for_reconciliation():
    entries = codex_display(
        {
            "type": "userMessage",
            "clientId": "dev-request-1",
            "content": [{"type": "text", "text": "继续排查"}],
        }
    )
    assert entries[0][0:2] == ("user", "继续排查")
    assert entries[0][2]["entryId"].startswith("codex:")
    assert entries[0][2]["origin"] == "native"
    assert entries[0][2]["clientRequestId"] == "dev-request-1"


def codex_answer(*answers):
    rows = [
        {
            "question": "Choose a platform",
            "answer": answer,
            "questionItemId": json.dumps(["request_user_input_async", "call_private", index]),
        }
        for index, answer in enumerate(answers)
    ]
    return f"<send_user_message_question_reply>\n{json.dumps(rows)}\n</send_user_message_question_reply>"


def test_codex_answer_receipt_is_only_live_progress():
    reply = {
        "type": "userMessage",
        "id": "answer",
        "clientId": "system-receipt",
        "content": [{"type": "text", "text": codex_answer("Linux", "Android")}],
    }
    client = Codex({"native": "native"})
    tool = {"type": "commandExecution", "id": "tool", "command": "check"}
    for method, item in [("item/started", tool), ("item/started", reply), ("item/completed", reply)]:
        client.event({"method": method, "params": {"threadId": "native", "item": item}})
    live = client.live_entries()
    assert [row[0] for row in live] == ["tool", "progress"]
    entries = [("user", "Run checks"), *codex_display(tool), *codex_display(reply), *live]
    page = projects.progress("running", entries)
    assert [row["text"] for row in page["messages"]] == ["Run checks"]
    assert [row["role"] for row in page["live"]] == ["tool", "progress"]
    assert page["live"][-1]["text"] == "已答复 · Linux · Android"
    for token in ("send_user_message", "call_private", "system-receipt", "questionItemId"):
        assert token not in json.dumps(page)
    entries.append(("assistant", "Done", {"phase": "final_answer"}))
    done = projects.progress("idle", entries)
    assert [row["text"] for row in done["messages"]] == ["Run checks", "Done"]
    assert not done["live"]


@pytest.mark.parametrize(
    "text",
    [
        "为什么出现 <send_user_message_question_reply>？",
        "Example: " + codex_answer("Linux"),
        codex_answer("Linux") + " is an example",
        codex_answer("Linux").replace("request_user_input_async", "other"),
        codex_answer("Linux")[:-4],
        "<send_user_message_question_reply>invalid</send_user_message_question_reply>",
        codex_answer(),
    ],
)
def test_codex_preserves_ordinary_input_mentioning_receipts(text):
    item = {"type": "userMessage", "clientId": "mine", "content": [{"type": "text", "text": text}]}
    (row,) = codex_display(item)
    assert row[:2] == ("user", text)
    assert row[2]["clientRequestId"] == "mine"


def test_native_assistant_projection_has_a_stable_playback_id():
    first = codex_display({"type": "agentMessage", "id": "item-42", "text": "完成"})
    second = codex_display({"type": "agentMessage", "id": "item-42", "text": "完成"})
    assert first == second
    assert first[0][0:2] == ("assistant", "完成")
    assert first[0][2]["entryId"].startswith("codex:")


def test_progress_keeps_the_stable_playback_id():
    page = projects.progress(
        "idle",
        [("assistant", "完成", {"entryId": "codex:stable-1"})],
    )
    assert page["messages"] == [{"role": "assistant", "text": "完成", "entryId": "codex:stable-1"}]


def test_progress_keeps_recent_user_inputs_before_filling_latest_output():
    entries = [
        ("user", "第一个输入", {"origin": "native"}),
        *[("tool", f"工具输出 {index}") for index in range(30)],
        ("user", "第二个输入", {"origin": "native"}),
        *[("progress", f"进度 {index}") for index in range(30, 60)],
    ]
    page = projects.progress("running", entries)
    texts = [item["text"] for item in page["messages"]]
    assert "第一个输入" in texts
    assert "第二个输入" in texts
    assert "进度 59" in [item["text"] for item in page["live"]]
    assert len(texts) <= 24


def test_progress_preserves_user_and_final_agent_rows_as_semantic_history():
    entries = [
        ("user", "旧输入", {"entryId": "u1", "origin": "native"}),
        ("assistant", "旧结果", {"entryId": "a1", "phase": "final"}),
        ("user", "当前输入", {"entryId": "u2", "origin": "native"}),
        ("tool", "运行命令\n$ make test", {"entryId": "t2"}),
        ("assistant", "当前过程", {"entryId": "a2", "phase": "commentary"}),
    ]
    page = projects.progress("running", entries)
    assert [(item["role"], item["text"]) for item in page["messages"]] == [
        ("user", "旧输入"),
        ("assistant", "旧结果"),
        ("user", "当前输入"),
    ]
    assert [item["role"] for item in page["live"]] == ["tool", "assistant"]


def test_progress_treats_codex_final_answer_phase_as_the_durable_result():
    entries = [
        ("user", "完成这轮", {"entryId": "u1", "origin": "native"}),
        ("assistant", "中间说明", {"entryId": "a1", "phase": "commentary"}),
        ("tool", "运行命令\n$ test", {"entryId": "t1"}),
        ("assistant", "最终结果", {"entryId": "a2", "phase": "final_answer"}),
    ]
    page = projects.progress("idle", entries)
    assert [(item["role"], item["text"]) for item in page["messages"]] == [
        ("user", "完成这轮"),
        ("assistant", "最终结果"),
    ]
    assert page["live"] == []


def test_progress_drops_historical_commentary_but_keeps_user_inputs():
    entries = [
        ("user", "上一轮输入", {"entryId": "u1", "origin": "native"}),
        ("assistant", "被中断的中间说明", {"entryId": "a1", "phase": "commentary"}),
        ("user", "当前输入", {"entryId": "u2", "origin": "native"}),
        ("assistant", "当前中间说明", {"entryId": "a2", "phase": "commentary"}),
        ("tool", "最新工具", {"entryId": "t2"}),
    ]
    page = projects.progress("running", entries)
    assert [(item["role"], item["text"]) for item in page["messages"]] == [
        ("user", "上一轮输入"),
        ("user", "当前输入"),
    ]
    assert [(item["role"], item["text"]) for item in page["live"]] == [
        ("assistant", "当前中间说明"),
        ("tool", "最新工具"),
    ]


def test_progress_keeps_live_user_input_and_only_latest_assistant():
    entries = [
        ("user", "当前输入", {"entryId": "u1", "origin": "native", "live": True}),
        ("assistant", "较早中间说明", {"entryId": "a1", "phase": "commentary", "live": True}),
        ("tool", "工具输出", {"entryId": "t1", "live": True}),
        ("assistant", "最新中间说明", {"entryId": "a2", "phase": "commentary", "live": True}),
    ]
    page = projects.progress("running", entries)
    assert page["messages"] == [
        {"role": "user", "text": "当前输入", "origin": "native", "entryId": "u1"}
    ]
    assert [(item["role"], item["text"]) for item in page["live"]] == [
        ("tool", "工具输出"),
        ("assistant", "最新中间说明"),
    ]


def test_codex_model_projection_includes_reasoning_efforts():
    model = Codex._model_item(
        {
            "id": "gpt-test",
            "displayName": "测试模型",
            "defaultReasoningEffort": "medium",
            "supportedReasoningEfforts": [
                {"reasoningEffort": "low", "description": "fast"},
                {"reasoningEffort": "medium", "description": "balanced"},
            ],
        }
    )
    assert model == {
        "id": "gpt-test",
        "title": "测试模型",
        "efforts": ["low", "medium"],
        "defaultEffort": "medium",
    }


@pytest.mark.asyncio
async def test_opencode_models_include_all_variants_and_do_not_truncate():
    client = OpenCode({"native": "ses_123"})

    async def get(path):
        assert path == "/api/model"
        return {
            "all": {
                "openai": {
                    "models": {
                        "gpt-map": {
                            "name": "映射模型",
                            "variants": {"low": {}, "high": {"settings": {}}},
                            "experimental": {"defaultVariant": "high"},
                        }
                    }
                }
            }
        }

    client.get = get
    result = await client.models()
    assert result["models"] == [
        {
            "id": "openai/gpt-map",
            "title": "映射模型",
            "provider": "openai",
            "efforts": ["low", "high"],
            "defaultEffort": "high",
        }
    ]

    client = OpenCode({"native": "ses_123"})

    async def get_many(path):
        return [
            {
                "providerID": "openai",
                "modelID": f"model-{i}",
                "name": f"模型 {i}",
                "variants": [{"id": "medium"}],
            }
            for i in range(205)
        ]

    client.get = get_many
    result = await client.models()
    assert len(result["models"]) == 205
    assert result["models"][-1]["id"] == "openai/model-204"


@pytest.mark.asyncio
async def test_opencode_effort_only_updates_the_current_model(tmp_path):
    client = OpenCode({"native": "ses_123"})
    posted = []
    project = tmp_path / "project"
    project.mkdir()

    async def get(path):
        if path == client.path:
            return {
                "id": client.ident,
                "location": {"directory": str(project)},
                "model": {"providerID": "openai", "id": "gpt-test", "variant": "low"},
            }
        if path == "/api/model":
            return [
                {
                    "providerID": "openai",
                    "modelID": "gpt-test",
                    "variants": [{"id": "low"}, {"id": "high"}],
                }
            ]
        return []

    async def post(path, data):
        posted.append((path, data))
        return {"data": {"sessionID": client.ident}}

    client.get = get
    client.post = post
    client.grant["directory"] = str(project)
    await client.verify_project()
    assert await client.send("idle", "继续", "request-1", lambda: None, effort="high") == "accepted"
    assert posted[0] == (
        client.path + "/model",
        {"model": {"providerID": "openai", "id": "gpt-test", "variant": "high"}},
    )


def test_native_queue_projection_keeps_request_id_without_private_fields():
    items = [
        {
            "id": "msg_dev-request-2",
            "input": [{"type": "text", "text": "检查服务状态"}],
            "private": "do not expose",
        }
    ]
    assert queued_details(items) == [
        {
            "text": "检查服务状态",
            "clientRequestId": "dev-request-2",
            "delivery": "queued",
            "origin": "native",
        }
    ]


@pytest.fixture
def client(machine, monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    folder = workspace / "robot"
    folder.mkdir()
    (workspace / ".hidden").mkdir()
    executable = tmp_path / "opencode-cli.exe"
    executable.touch()
    machine.cfg.agents["bot"].runner = Runner(kind="acp", argv=[str(executable), "acp"])
    calls = []

    class Fake:
        def __init__(self, grant):
            self.grant = grant

        @asynccontextmanager
        async def connect(self):
            yield self

        async def entries(self):
            yield Entry(str(folder), "ses_private", "机器人", 100)
            yield Entry(str(machine.home), "ses_node", "private", 101)
            yield Entry(str(folder / "missing"), "ses_missing", "missing", 100)
            for n in range(81):
                yield Entry(str(folder), f"ses_other{n}", f"topic {n}", n)

        async def verify(self):
            assert self.grant["directory"] == str(folder)
            return "idle"

        async def start(self, text, key, check):
            check()
            calls.append((self.grant["directory"], text))
            if text == "lost":
                raise OSError()
            return f"ses_new{len(calls)}"

    monkeypatch.setitem(projects.PROVIDERS, "opencode", Fake)
    data = {"device": "phone", "workspace": str(workspace)}
    for _ in range(2):
        assert machine.management.owner_action("enable-development", json.dumps(data).encode()) == {
            "providers": ["opencode"]
        }
    phone = device(machine, "phone")
    (source,) = phone.version()[1]["admin"]["developmentSources"]
    assert source["agent"] == "bot" and source["workspace"] is True
    return phone, source["id"], calls, workspace


@pytest.fixture
async def shared(machine, monkeypatch):
    calls = []
    machine.last_native_key = None

    class Fake:
        def __init__(self, grant):
            assert grant["native"] in (None, "native123")

        async def entries(self):
            yield Entry(str(machine.home.parent), "native123", "My project", 100)

        @asynccontextmanager
        async def connect(self):
            yield self

        async def verify(self):
            return "running"

        async def read(self, state):
            return state, [("assistant", "new progress")]

        async def send(self, state, text, key, check):
            check()
            machine.last_native_key = key
            calls.append(text)
            if text == "uncertain":
                raise OSError()
            return "queued"

    monkeypatch.setitem(projects.PROVIDERS, "codex", Fake)
    machine.cfg.agents["bot"].runner = Runner(kind="acp", adapter="codex")
    monkeypatch.setattr(development, "native_client", lambda *_: "codex")
    with pytest.raises(ValueError):
        development.configure(machine, None, True)
    development.configure(machine, "phone", True)
    phone = device(machine, "phone")
    source = phone.version()[1]["admin"]["developmentSources"][0]["id"]

    async def run(method, **params):
        return await phone.dispatch(
            rpc.Request(
                jsonrpc="2.0",
                id="req",
                method="development." + method,
                params=dict(source=source, **params),
            )
        )

    project = (await run("list"))["items"][0]["id"]
    session = (await run("list", project=project))["items"][0]["id"]
    result = await run("open", project=project, session=session)
    assert await run("open", project=project, session=session) == result
    return result["share"], calls


def device(node, ident):
    return Session(
        node, node.store.db.execute("SELECT * FROM devices WHERE id=?", (ident,)).fetchone()
    )


async def test_active_sessions_remain_discoverable_outside_recent_four(machine, shared):
    share, _ = shared
    db = machine.store.db
    row = db.execute("SELECT * FROM development_sessions WHERE id=?", (share,)).fetchone()
    with db:
        for i in range(5):
            db.execute(
                "INSERT INTO development_sessions(id,source,title,directory,native,touched) "
                "VALUES(?,?,?,?,?,?)",
                (
                    str(i),
                    row["source"],
                    str(i),
                    row["directory"],
                    f"turn{i}",
                    row["touched"] + i + 1,
                ),
            )
    requests = machine.requests
    client = requests.clients[share] = SimpleNamespace(live_active=True)
    requests.ready[share] = asyncio.Event()
    requests.ready[share].set()
    phone = device(machine, "phone")
    cards = phone.version()[1]["admin"]["development"]
    assert len(cards) == 5 and cards[-1]["id"] == share and cards[-1]["state"] == "running"
    client.live_active = False
    assert len(phone.version()[1]["admin"]["development"]) == 4


async def test_share_state_only_reports_verified_activity_or_open_prompts(machine, shared):
    share, _ = shared
    phone = device(machine, "phone")
    requests = machine.requests

    def summary():
        requests.update_revision()
        return phone.version()[1]["admin"]["development"][0]

    client = requests.clients[share] = SimpleNamespace(live_active=True)
    ready = requests.ready[share] = asyncio.Event()
    assert "state" not in summary()
    before = requests.revision
    ready.set()
    assert summary()["state"] == "running"
    assert requests.revision > before
    before = requests.revision
    assert summary()["state"] == "running" and requests.revision == before
    client.live_active = False
    assert summary()["state"] == "idle" and requests.revision > before
    requests.pending[share] = {"test": SimpleNamespace(data={"id": "confirm"})}
    assert summary()["state"] == "waiting" and summary()["pending"] == "confirm"
    assert "development" not in device(machine, "other").version()[1]["admin"]


@pytest.mark.parametrize("remove_binding", [False, True])
async def test_scope_receipts_and_revocation(machine, shared, remove_binding):
    share, calls = shared
    phone = device(machine, "phone")
    other = device(machine, "other")
    (summary,) = phone.version()[1]["admin"]["development"]
    assert summary.pop("updatedAt") > 0
    assert summary.pop("project") == machine.home.parent.name
    assert summary == {"id": share, "agent": "bot", "provider": "codex", "title": "My project"}
    assert "development" not in other.version()[1]["admin"]
    req = rpc.Request(
        jsonrpc="2.0",
        id="a",
        method="development.send",
        params={"share": share, "text": "work", "clientRequestId": "r"},
    )
    with pytest.raises(PermissionError):
        await other.dispatch(req)
    for _ in range(2):
        assert await phone.dispatch(req) == {"state": "queued"}
    assert machine.last_native_key == "r"
    req.params["text"] = "uncertain"
    with pytest.raises(ValueError):
        await phone.dispatch(req)
    req.params["clientRequestId"] = "r2"
    for _ in range(2):
        assert await phone.dispatch(req) == {"state": "unknown"}
    assert calls == ["work", "uncertain"]
    with machine.store.db as db:
        if remove_binding:
            db.execute("DELETE FROM devices WHERE id='phone'")
        else:
            development.configure(machine, "phone", False)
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


async def test_slow_native_history_does_not_block_control_dispatch(machine, shared, monkeypatch):
    share, calls = shared
    reading = asyncio.Event()
    release = asyncio.Event()
    provider = projects.PROVIDERS["codex"]
    client = provider({"native": "native123"})

    async def read(state):
        reading.set()
        await release.wait()
        return state, []

    async def interrupt(start_queued):
        calls.append("interrupt")
        return {"state": "interrupted"}

    async def approve(value, check):
        check()
        calls.append("approve")

    async def ensure(grant):
        return client

    monkeypatch.setattr(provider, "watch", None, raising=False)
    monkeypatch.setattr(machine.requests, "ensure", ensure)
    client.read = read
    client.interrupt = interrupt
    prompt = Prompt("run tests", approve)
    machine.requests.pending[share] = {1: prompt}

    async def dispatch(query):
        return await projects.dispatch(machine, "phone", query)

    history = asyncio.create_task(dispatch(rpc.DevelopmentRead(share=share)))
    try:
        await asyncio.wait_for(reading.wait(), 1)
        for query in (
            rpc.DevelopmentReply(share=share, prompt=prompt.data["id"], decision="allowOnce"),
            rpc.DevelopmentSend(share=share, text="send", clientRequestId="x"),
            rpc.DevelopmentInterrupt(share=share),
        ):
            await asyncio.wait_for(dispatch(query), 1)
        assert calls == ["approve", "send", "interrupt"] and not history.done()
    finally:
        release.set()
        await history


async def test_native_read_timeout_is_not_reported_as_offline(machine, shared, monkeypatch):
    share, _ = shared

    class SlowProvider:
        def __init__(self, grant):
            self.grant = grant

        @asynccontextmanager
        async def connect(self):
            yield self

        async def verify(self):
            raise asyncio.TimeoutError()

    monkeypatch.setitem(projects.PROVIDERS, "codex", SlowProvider)
    result = await projects.dispatch(machine, "phone", rpc.DevelopmentRead(share=share))
    assert result["state"] == "unknown"
    assert "超时" in result["reason"]


async def test_codex_command_and_question_events():
    client = Codex({"native": "native"})
    client.pending = {}
    out = []

    async def send(data):
        out.append(json.loads(data))

    client.ws = SimpleNamespace(send=send)
    event = {
        "method": "item/commandExecution/requestApproval",
        "id": 9,
        "params": {"threadId": "native", "turnId": "turn", "command": "pytest", "cwd": "/project"},
    }
    client.event(event)
    first = client.pending[9]
    assert "pytest" in first.data["detail"] and "/project" in first.data["detail"]
    await first.submit(False, lambda: None)
    assert out.pop() == {"id": 9, "result": {"decision": "decline"}}
    client.event({"method": "serverRequest/resolved", "params": {"threadId": "native", "requestId": 9}})
    assert not client.pending
    event["params"]["additionalPermissions"] = {"network": True}
    assert not codex_prompt(client, event)
    question = {
        "id": "platform",
        "question": "Choose a platform",
        "options": [{"label": "Linux", "description": "x86"}],
    }
    ask = {
        "id": 10,
        "method": "item/tool/requestUserInput",
        "params": {"threadId": "other", "turnId": "turn", "questions": [question]},
    }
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
    client.event({"method": "turn/completed", "params": {"threadId": "native", "turn": {"id": "turn"}}})
    assert not client.pending
    question["isSecret"] = True
    assert not codex_prompt(client, ask)


async def test_codex_live_events_are_readable_and_versioned():
    client = Codex({"native": "native"})
    client.event(
        {
            "method": "turn/started",
            "params": {"threadId": "native", "turn": {"id": "turn"}},
        }
    )
    client.event(
        {
            "method": "item/started",
            "params": {
                "threadId": "native",
                "item": {"id": "item", "type": "agentMessage", "text": None},
            },
        }
    )
    before = client.live_revision
    client.event(
        {
            "method": "item/agentMessage/delta",
            "params": {"threadId": "native", "itemId": "item", "delta": "实时输出"},
        }
    )
    assert client.live_revision > before
    assert client.live_active
    live = client.live_entries()
    assert live[0][0:2] == ("assistant", "实时输出")
    assert live[0][2]["entryId"].startswith("codex:")
    client.event(
        {
            "method": "turn/completed",
            "params": {"threadId": "native", "turn": {"id": "turn"}},
        }
    )
    assert not client.live_active


async def test_codex_new_user_item_starts_a_new_live_slice():
    client = Codex({"native": "native"})
    client.event(
        {
            "method": "turn/started",
            "params": {"threadId": "native", "turn": {"id": "turn"}},
        }
    )
    client.event(
        {
            "method": "item/started",
            "params": {
                "threadId": "native",
                "item": {
                    "id": "old-tool",
                    "type": "commandExecution",
                    "command": "old command",
                },
            },
        }
    )
    client.event(
        {
            "method": "item/started",
            "params": {
                "threadId": "native",
                "item": {
                    "id": "new-user",
                    "type": "userMessage",
                    "content": [{"type": "text", "text": "巡检合入也要保留"}],
                },
            },
        }
    )
    client.event(
        {
            "method": "item/started",
            "params": {
                "threadId": "native",
                "item": {
                    "id": "new-tool",
                    "type": "commandExecution",
                    "command": "new command",
                },
            },
        }
    )
    live = client.live_entries()
    assert [item[0] for item in live] == ["user", "tool"]
    assert all("old command" not in item[1] for item in live)
    assert "巡检合入也要保留" in live[0][1]


async def test_codex_late_watcher_keeps_an_active_item_live():
    client = Codex({"native": "native"})
    client.event(
        {
            "method": "item/started",
            "params": {
                "threadId": "native",
                "item": {"id": "item", "type": "commandExecution", "command": "pwd"},
            },
        }
    )
    assert client.live_active


async def test_native_model_selection_is_forwarded(tmp_path):
    codex = Codex({"native": "native"})
    calls = []

    async def codex_rpc(method, **params):
        calls.append((method, params))
        if method == "model/list":
            return {"data": [{"id": "gpt-test", "displayName": "测试模型"}]}
        if method == "thread/resume":
            return {
                "thread": {
                    "id": "native",
                    "cwd": codex.grant["directory"],
                    "status": {"type": "idle"},
                }
            }
        return {}

    codex.grant["directory"] = str(tmp_path)
    codex.rpc = codex_rpc
    assert await codex.send("idle", "继续", "key", lambda: None, model="gpt-test") == "accepted"
    assert calls[-1][0] == "turn/start"
    assert calls[-1][1]["model"] == "gpt-test"

    opencode = OpenCode({"native": "ses_123"})
    posted = []

    async def get(path):
        if path == "/api/model":
            return {"all": {"openai": {"models": {"gpt-test": {"name": "测试模型"}}}}}
        if path == opencode.path:
            return {"id": "ses_123", "location": {"directory": str(tmp_path)}}
        if path == "/api/session/active":
            return []
        return []

    async def post(path, data):
        posted.append((path, data))
        return {"data": {"sessionID": "ses_123"}}

    opencode.get = get
    opencode.post = post
    opencode.grant["directory"] = str(tmp_path)
    assert (
        await opencode.send("idle", "继续", "key", lambda: None, model="openai/gpt-test")
        == "accepted"
    )
    assert posted[0] == (
        "/api/session/ses_123/model",
        {"model": {"providerID": "openai", "id": "gpt-test"}},
    )


async def test_opencode_stale_decision_and_choice_mapping():
    client = OpenCode({"native": "ses_123"})
    current = []
    out = []

    async def get(path):
        return current.copy()

    async def post(path, data):
        out.append((path, data))

    client.get = get
    client.post = post
    permission = {"id": "per_1", "sessionID": client.ident, "action": "shell", "resources": ["test"]}
    prompt = opencode_prompt(client, "permission", permission)
    with pytest.raises(ValueError):
        await prompt.submit(True, lambda: None)
    current.append(permission)
    await prompt.submit(True, lambda: None)
    assert out.pop() == (client.path + "/permission/per_1/reply", {"decision": "once"})
    item = {
        "id": "frm_1",
        "sessionID": client.ident,
        "title": "Confirm",
        "fields": [
            {"type": "boolean", "key": "ok"},
            {"type": "multiselect", "key": "targets", "options": [{"label": "Phone", "value": "arm"}]},
            {"type": "string", "key": "name"},
        ],
    }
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


async def test_opencode_active_send_steers_at_the_next_step_boundary():
    client = OpenCode({"native": "ses_123"})
    posted = []

    async def post(path, data):
        posted.append((path, data))
        return {"data": {"sessionID": client.ident}}

    client.post = post
    assert await client.send("running", "纠正方向", "request-1", lambda: None) == "steered"
    assert posted == [
        (
            client.path + "/prompt",
            {"text": "纠正方向", "id": "msg_request-1", "delivery": "steer"},
        )
    ]


async def test_opencode_read_keeps_native_content_order():
    client = OpenCode({"native": "ses_123"})

    async def get(path):
        if path.endswith("/message?limit=24&order=desc"):
            return [
                {
                    "type": "assistant",
                    "id": "assistant-1",
                    "content": [
                        {"type": "tool", "name": "git", "state": {"status": "running"}},
                        {"type": "reasoning", "text": "先检查巡检合入"},
                        {"type": "text", "text": "正在检查", "phase": "commentary"},
                    ],
                },
                {"type": "user", "id": "msg-request-1", "text": "巡检合入也要保留"},
            ]
        return []

    client.get = get
    state, entries = await client.read("running")
    assert state == "running"
    assert [item[0] for item in entries] == ["user", "tool", "progress", "assistant"]
    page = projects.progress(state, entries)
    assert [item["role"] for item in page["live"]] == ["tool", "progress", "assistant"]


async def test_opencode_read_keeps_terminal_assistant_text_as_final_result():
    client = OpenCode({"native": "ses_123"})

    async def get(path):
        if path.endswith("/message?limit=24&order=desc"):
            return [
                {
                    "type": "assistant",
                    "id": "assistant-2",
                    "finish": "stop",
                    "content": [{"type": "text", "text": "最终结果"}],
                },
                {
                    "type": "assistant",
                    "id": "assistant-1",
                    "finish": "tool-calls",
                    "content": [
                        {"type": "tool", "name": "git", "state": {"status": "completed"}},
                        {"type": "text", "text": "中间说明"},
                    ],
                },
                {"type": "user", "id": "msg-request-1", "text": "继续"},
            ]
        return []

    client.get = get
    state, entries = await client.read("idle")
    assert state == "idle"
    assistant_entries = [entry for entry in entries if entry[0] == "assistant"]
    assert [(text, meta.get("phase")) for _, text, meta in assistant_entries] == [
        ("中间说明", "commentary"),
        ("最终结果", "final"),
    ]
    page = projects.progress(state, entries)
    assert [(item["role"], item["text"]) for item in page["messages"]] == [
        ("user", "继续"),
        ("assistant", "最终结果"),
    ]
    assert page["live"] == []


async def test_codex_active_send_steers_and_only_returns_visible_text():
    client = Codex({"native": "native", "since": 2000})
    client.live_turn = "turn-1"
    calls = []

    async def rpc_call(method, **params):
        calls.append((method, params))
        t = 1 if params.get("cursor") else 2
        return {
            "data": [
                {
                    "startedAt": t,
                    "items": [
                        {"type": "agentMessage", "text": str(t)},
                        {"type": "reasoning", "text": "hidden"},
                    ],
                }
            ],
            "nextCursor": "previous" if t == 2 else None,
        }

    client.rpc = rpc_call

    async def steer_native(text, key, turn_id):
        calls.append(("codex steer", text, key, turn_id))

    client.steer_native = steer_native
    state, entries = await client.read("running")
    assert state == "running"
    assert [entry[0:2] for entry in entries] == [
        ("assistant", "1"),
        ("assistant", "2"),
    ]
    assert all(entry[2]["entryId"].startswith("codex:") for entry in entries)
    assert await client.send("running", "next", "id", lambda: None) == "steered"
    assert [item[0] for item in calls] == ["thread/turns/list"] * 2 + ["codex steer"]
    assert calls[-1][1:] == ("next", "id", "turn-1")


@pytest.mark.parametrize("complete_first", [False, True])
async def test_codex_fast_forward_only_starts_the_native_queue_head(complete_first):
    client = Codex({"native": "native"})
    client.live_turn = "turn-1"
    client.pending_steers["s"] = {"text": "never replay", "turnId": "turn-1"}
    calls = []

    async def rpc_call(method, **params):
        calls.append((method, params))
        if method == "thread/queue/list":
            return {"data": [{"id": "first"}, {"id": "second"}]}
        if method == "turn/interrupt" and complete_first:
            client.event(
                {
                    "method": "turn/completed",
                    "params": {"threadId": "native", "turn": {"id": "turn-1"}},
                }
            )
        return {}

    client.rpc = rpc_call
    assert await client.interrupt(start_queued=True) == {"state": "continued", "queued": 2}
    assert [method for method, _ in calls] == [
        "thread/queue/list",
        "turn/interrupt",
        "thread/queue/start",
    ]
    assert calls[-1][1] == {"threadId": "native", "queuedSubmissionId": "first"}
    assert not client.steer_pending()


@pytest.mark.parametrize("provider", [Codex, OpenCode])
async def test_empty_queue_at_confirmation_does_not_stop_current_turn(provider):
    client = provider({"native": "ses_123"})

    async def no_queue(*args, **params):
        if provider is Codex:
            assert args == ("thread/queue/list",)
            return {"data": []}
        assert args[0].endswith("/inbox")
        return [{"id": "s1", "type": "user", "delivery": "steer"}]

    if provider is Codex:
        client.live_turn = "turn-1"
        client.pending_steers["s1"] = {"turnId": "turn-1", "text": "steering"}
        client.rpc = no_queue
    else:
        client.get = no_queue
    assert await client.interrupt(start_queued=True) == {"state": "idle", "queued": 0}
    if provider is Codex:
        assert client.live_turn == "turn-1" and list(client.pending_steers) == ["s1"]


async def test_old_codex_read_cannot_clear_new_steer():
    client = Codex({"native": "thread"})
    gate = asyncio.Event()
    entered = asyncio.Event()

    async def rpc_call(method, **params):
        if method == "thread/turns/list":
            entered.set()
            await gate.wait()
            return {"data": []}
        assert method == "turn/steer"
        return {}

    client.rpc = rpc_call
    read = asyncio.create_task(client.read("idle"))
    await entered.wait()
    client.event(
        {"method": "turn/started", "params": {"threadId": "thread", "turn": {"id": "new"}}}
    )
    await client.steer_native("update", "s", "new")
    gate.set()
    await read
    assert list(client.pending_steers) == ["s"]


async def test_codex_active_send_uses_durable_queue_without_a_turn_id():
    client = Codex({"native": "native"})
    calls = []

    async def rpc_call(method, **params):
        calls.append((method, params))
        if method == "thread/turns/list":
            return {"data": []}
        return {}

    client.rpc = rpc_call
    assert await client.send("running", "next", "id", lambda: None) == "queued"
    assert [method for method, _ in calls] == ["thread/turns/list", "thread/queue/add"]


@pytest.mark.parametrize("state", ["idle", "running"])
async def test_codex_read_keeps_steers_after_their_turn_and_follow_up(state):
    client = Codex({"native": "native"})
    calls = []

    def user(key, text):
        return {
            "type": "userMessage",
            "id": "row-" + key,
            "clientId": key,
            "content": [{"type": "text", "text": text}],
        }

    async def rpc_call(method, **params):
        assert method == "thread/turns/list"
        calls.append(params)
        if params.get("cursor") is None:
            return {
                "data": [
                    {
                        "id": "new",
                        "status": "inProgress" if state == "running" else "completed",
                        "items": [
                            user("q", "下一轮"),
                            {
                                "type": "agentMessage",
                                "id": "now",
                                "text": "正在继续处理",
                                "phase": "commentary" if state == "running" else "final_answer",
                            },
                        ],
                    }
                ],
                "nextCursor": "older",
            }
        items = [user("first", "开始")]
        if params["itemsView"] == "full":
            items.extend(
                [
                    {"type": "commandExecution", "id": "cmd", "command": "old"},
                    user("s1", "继续"),
                    user("s2", "继续"),
                ]
            )
        items.append({"type": "agentMessage", "id": "end", "phase": "final_answer", "text": "好了"})
        return {"data": [{"id": "old", "status": "completed", "items": items}]}

    client.rpc = rpc_call
    page = projects.progress(*await client.read(state))
    assert page["state"] == state
    assert [m["clientRequestId"] for m in page["messages"] if m["role"] == "user"] == [
        "first",
        "s1",
        "s2",
        "q",
    ]
    assert [m["text"] for m in page["messages"] + page["live"]] == [
        "开始",
        "继续",
        "继续",
        "好了",
        "下一轮",
        "正在继续处理",
    ]
    assert [p.get("cursor") for p in calls] == [None, "older"]
    assert all(p["itemsView"] == "full" and p["deferImages"] and p["limit"] == 1 for p in calls)


async def test_codex_full_pages_stop_at_twelve_turns_and_drop_old_tool_output():
    client = Codex({"native": "native"})
    calls = []

    async def read_turn(method, **params):
        calls.append(params["cursor"])
        number = 20 - len(calls)
        turn = {
            "id": str(number),
            "status": {"type": "completed"},
            "items": [
                {"type": "commandExecution", "command": "previous command"},
                {"type": "agentMessage", "text": str(number), "phase": "final_answer"},
            ],
        }
        return {"data": [turn], "nextCursor": str(number)}

    client.rpc = read_turn
    _, entries = await client.read("idle")
    assert calls == [None] + [str(i) for i in range(19, 8, -1)]
    assert [entry[1] for entry in entries] == list(map(str, range(8, 20)))


async def test_codex_queue_change_wakes_the_native_projection():
    client = Codex({"native": "native"})
    before = client.live_revision
    client.event({"method": "thread/queue/changed", "params": {"threadId": "native"}})
    assert client.live_revision == before + 1


async def test_codex_queue_native_uses_the_shared_app_server_queue():
    client = Codex({"native": "native"})
    calls = []

    async def rpc_call(method, **params):
        calls.append((method, params))
        return {"queuedSubmission": {"id": "queued-1"}}

    client.rpc = rpc_call
    await client.queue_native("继续测试", "app-request-1")
    assert calls == [
        (
            "thread/queue/add",
            {
                "threadId": "native",
                "input": [{"type": "text", "text": "继续测试"}],
                "clientUserMessageId": "app-request-1",
            },
        )
    ]


async def test_codex_steer_native_uses_the_active_turn_boundary():
    client = Codex({"native": "native"})
    calls = []

    async def rpc_call(method, **params):
        calls.append((method, params))
        return {}

    client.rpc = rpc_call
    await client.steer_native("继续测试", "app-request-1", "turn-1")
    assert calls == [
        (
            "turn/steer",
            {
                "threadId": "native",
                "expectedTurnId": "turn-1",
                "input": [{"type": "text", "text": "继续测试"}],
                "clientUserMessageId": "app-request-1",
            },
        )
    ]


async def test_codex_interrupt_starts_the_parked_queue():
    client = Codex({"native": "native"})
    client.live_turn = "turn-1"
    calls = []

    async def rpc_call(method, **params):
        calls.append((method, params))
        if method == "thread/queue/list":
            return {
                "data": [
                    {
                        "id": "queue-1",
                        "input": [{"type": "text", "text": "运行剩余测试"}],
                    }
                ]
            }
        return {}

    client.rpc = rpc_call
    assert await client.interrupt(start_queued=True) == {"state": "continued", "queued": 1}
    assert [method for method, _ in calls] == [
        "thread/queue/list",
        "turn/interrupt",
        "thread/queue/start",
    ]
    assert calls[-1][1] == {
        "threadId": "native",
        "queuedSubmissionId": "queue-1",
    }


async def test_development_attachment_is_materialized_for_native_tools(machine, tmp_path):
    import hashlib

    from link_node.projects import materialize_attachments

    metadata = {
        "id": "attachment-1",
        "name": "error log.txt",
        "mime": "text/plain",
        "size": 11,
        "sha256": hashlib.sha256(b"hello world").hexdigest(),
    }
    machine.store.attachments.stage("east/owner", metadata, 0, b"hello world", complete=True)
    project = tmp_path / "project"
    project.mkdir()
    paths = await materialize_attachments(
        machine,
        "phone",
        {"directory": str(project)},
        [metadata],
    )
    assert paths == [".link/attachments/attachment-1-error log.txt"]
    assert (project / paths[0]).read_bytes() == b"hello world"


async def test_opencode_interrupt_promotes_the_first_queued_input():
    client = OpenCode({"native": "ses_123"})
    calls = []

    async def post(path, data):
        calls.append(("post", path, data))
        return {"data": {"interrupted": True}}

    async def patch(path, data):
        calls.append(("patch", path, data))

    async def get(path):
        calls.append(("get", path))
        if path.endswith("/inbox"):
            return [
                {
                    "id": "msg_1",
                    "type": "user",
                    "delivery": "queue",
                    "payload": {"text": "继续运行测试"},
                }
            ]
        return []

    client.post = post
    client.patch = patch
    client.get = get
    assert await client.interrupt(start_queued=True) == {"state": "continued", "queued": 1}
    assert calls == [
        ("get", client.path + "/inbox"),
        ("post", client.path + "/interrupt?resume=true", {}),
        ("patch", client.path + "/inbox/msg_1", {"delivery": "steer"}),
    ]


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


def browse(source, operation="list", **params):
    return rpc.Request(
        jsonrpc="2.0",
        id="1",
        method="development." + operation,
        params=dict(source=source, **params),
    )


async def test_discovery_and_authority(machine, client):
    phone, source, calls, workspace = client
    assert "developmentSources" not in phone.identity("owner")
    other = device(machine, "other")
    with pytest.raises(PermissionError):
        await other.dispatch(browse(source))
    with pytest.raises(ValueError):
        await phone.dispatch(
            rpc.Request(
                jsonrpc="2.0",
                id="1",
                method="admin.action",
                params={"operation": "enable-development", "data": {}},
            )
        )
    with pytest.raises(ValueError):
        await phone.dispatch(browse(source, directory=str(workspace)))
    page = await phone.dispatch(browse(source))
    (project,) = page["items"]
    assert project["title"] == "robot" and project["count"] == 82
    pid = project["id"]
    page = await phone.dispatch(browse(source, project=pid))
    assert len(page["items"]) == 80 and page["more"]
    assert "ses_private" not in json.dumps(page) and str(workspace) not in json.dumps(page)
    tail = await phone.dispatch(browse(source, project=pid, offset=80))
    assert len(tail["items"]) == 2 and not tail["more"]
    with pytest.raises(ValueError):
        await phone.dispatch(browse(source, "open", project=pid, session="ses_private"))
    for row in page["items"][:6]:
        result = await phone.dispatch(browse(source, "open", project=pid, session=row["id"]))
        assert result["state"] == "opened"
    assert len(phone.version()[1]["admin"]["development"]) == 4
    assert not calls
    development.configure(machine, "phone", False)
    with pytest.raises(PermissionError):
        await phone.dispatch(browse(source))
    assert not machine.store.db.execute("SELECT 1 FROM development_sessions").fetchone()


async def test_workspace_and_unique_first_turn(machine, client):
    phone, source, calls, workspace = client
    folders = await phone.dispatch(browse(source, "folders"))
    (robot,) = folders["items"]
    assert robot["title"] == "robot"
    sub = await phone.dispatch(browse(source, "folders", parent=robot["id"]))
    assert sub["items"] == []

    def create(parent="root", text="test", key="request", **extra):
        return browse(source, "create", project=parent, text=text, clientRequestId=key, **extra)

    for name in ("../x", "x/y", r"x\y", "C:root", ".hidden", "CON", "robot", "x.", "file:stream"):
        with pytest.raises(ValueError):
            await phone.dispatch(create(folders["parent"], folder=name))
    assert not calls
    req = create(folders["parent"], folder="new-项目")
    result = await phone.dispatch(req)
    assert result["state"] == "opened" and (workspace / "new-项目").is_dir()
    assert await device(machine, "phone").dispatch(req) == result
    assert calls == [(str(workspace / "new-项目"), "test")]
    with pytest.raises(ValueError):
        await phone.dispatch(create(folders["parent"], folder="x", text="changed"))
    assert (await phone.dispatch(create(robot["id"], key="2")))["state"] == "opened"
    project = (await phone.dispatch(browse(source)))["items"][0]["id"]
    with pytest.raises(PermissionError):
        await phone.dispatch(create(project, key="dir", folder="new"))
    for _ in range(2):
        assert (await phone.dispatch(create(project, "lost", "3")))["state"] == "unknown"
    assert len(calls) == 3
    with machine.store.db as db:
        db.execute("DELETE FROM devices WHERE id='phone'")
        for table in ("development_sessions", "development_sources", "project_receipts"):
            assert not db.execute(f"SELECT * FROM {table}").fetchall()


async def test_workspace_rejects_replaced_directories(machine, client, tmp_path):
    phone, source, calls, workspace = client
    root = await phone.dispatch(browse(source, "folders"))
    path = workspace / "robot"
    path.rename(workspace / "saved")
    try:
        path.symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError):
        await phone.dispatch(
            browse(
                source, "create", project=root["items"][0]["id"], text="start", clientRequestId="a"
            )
        )
    assert not calls
    assert "robot" not in [
        i["title"] for i in (await phone.dispatch(browse(source, "folders")))["items"]
    ]
    development.configure(machine, "phone", True)
    fresh = phone.version()[1]["admin"]["developmentSources"][0]
    assert "workspace" not in fresh
    with pytest.raises(PermissionError):
        await phone.dispatch(browse(fresh["id"], "folders"))


@pytest.mark.parametrize("restore", [False, True])
async def test_generic_acp_sessions_outlive_recent_window_and_processes(
    machine, tmp_path, monkeypatch, restore, request
):
    import sys

    # This client has no access to the network, a model or any real login.
    stub = r"""
import sys,json
def emit(**packet):
 print(json.dumps(packet),flush=True)
msg=json.loads(input())
can_resume = sys.argv[1]=="True"
emit(id=msg["id"],result={"protocolVersion":1,"agentCapabilities":{"loadSession":can_resume}})
setup=json.loads(input())
if setup["method"]=="session/load":
 assert can_resume
 sid=setup["params"]["sessionId"]
 emit(id=setup["id"],result=None)
else:
 assert setup["method"]=="session/new"
 import uuid
 sid=uuid.uuid4().hex
 emit(id=setup["id"],result={"sessionId":sid})
msg=json.loads(input())
assert msg["params"]["sessionId"]==sid
emit(method="session/update",params={"sessionId":sid,"update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"ok"}}})
emit(id=msg["id"],result={"stopReason":"end_turn"})
"""
    monkeypatch.setattr(
        ACPProject, "_command", lambda self: [sys.executable, "-c", stub, str(restore)]
    )
    machine.cfg.agents["bot"].runner = Runner(kind="acp", adapter="pi")
    monkeypatch.setattr(development, "native_client", lambda *_: sys.executable)
    root = tmp_path / "work"
    root.mkdir()
    development.configure(machine, "phone", True, str(root))
    phone = device(machine, "phone")
    source = phone.version()[1]["admin"]["developmentSources"][0]["id"]
    project = (await phone.dispatch(browse(source)))["items"][0]["id"]

    async def create(n):
        return await phone.dispatch(
            browse(source, "create", project=project, clientRequestId=f"req{n}", text=f"hello{n}")
        )

    shares = [(await create(n))["share"] for n in range(5)]
    for ident in shares:
        await settle(machine, ident)
    visible = phone.version()[1]["admin"]["development"]
    assert len(visible) == 4 and shares[0] not in [item["id"] for item in visible]
    assert visible[0].get("historyOnly", False) != restore
    (machine.home / "node.json").write_text(machine.cfg.model_dump_json())
    machine.store.db.close()
    machine = Node(machine.home)
    request.addfinalizer(machine.store.db.close)
    phone = device(machine, "phone")
    sessions = await phone.dispatch(browse(source, project=project))
    assert len(sessions["items"]) == 5
    assert (await create(0))["share"] == shares[0]
    assert phone.version()[1]["admin"]["development"][0]["id"] == shares[0]
    sent = await projects.dispatch(
        machine,
        "phone",
        rpc.DevelopmentSend(share=shares[0], text="hello again", clientRequestId="another"),
    )
    assert sent["state"] == "accepted"
    await settle(machine, shares[0])
    page = await projects.dispatch(machine, "phone", rpc.DevelopmentRead(share=shares[0]))
    assert [m["text"] for m in page["messages"]] == ["hello0", "ok", "hello again", "ok"]


@pytest.mark.parametrize("length", [1200, 4596, 6000])
async def test_codex_late_attach_keeps_native_order_and_current_input(length):
    client = Codex({"native": "thread"})
    items = [
        {"type": "userMessage", "id": "now", "content": [{"type": "text", "text": "新" * 200}]},
        {"type": "agentMessage", "id": "note", "phase": "commentary", "text": "说明"},
        {"type": "commandExecution", "id": "one", "command": "first"},
        {"type": "commandExecution", "id": "two", "command": "second"},
    ]
    active = {"id": "active", "status": "inProgress", "items": items}
    history = [
        {
            "id": f"old-{i}",
            "status": "completed",
            "items": [
                {
                    "type": "userMessage",
                    "id": f"u{i}",
                    "content": [{"type": "text", "text": f"第{i}次检查"}],
                },
                {
                    "type": "agentMessage",
                    "id": f"a{i}",
                    "phase": "final_answer",
                    "text": "答" * length,
                },
            ],
        }
        for i in range(8)
    ]

    async def rpc_page(method, **params):
        assert method == "thread/turns/list"
        rows = [active, *history[::-1]]
        index = int(params.get("cursor") or 0)
        result = {"data": [rows[index]]}
        if index + 1 < len(rows):
            result["nextCursor"] = str(index + 1)
        return result

    client.rpc = rpc_page
    client.event(
        {
            "method": "item/started",
            "params": {"threadId": "thread", "turnId": "active", "item": items[-1]},
        }
    )
    for _ in range(2):
        page = projects.progress(*await client.read("running"))
        assert page["messages"][-1]["text"] == "新" * 200
        assert [r["text"].splitlines()[-1] for r in page["live"]] == ["说明", "$ first", "$ second"]
        assert [r["role"] for r in page["messages"][:-1]] == ["user", "assistant"] * (
            len(page["messages"]) // 2
        )
        assert len(json.dumps(page, ensure_ascii=False).encode()) < rpc.LIMIT


def test_newest_final_is_kept_even_when_older_answers_fill_frame():
    page = projects.progress(
        "idle",
        [
            (role, str(i) + "字" * 6000, {"entryId": f"{role}{i}", "phase": "final"})
            for i in range(12)
            for role in ("user", "assistant")
        ],
    )
    ids = [m["entryId"] for m in page["messages"]]
    assert ids[-2:] == ["user11", "assistant11"] and len(ids) % 2 == 0
    assert len(json.dumps(page, ensure_ascii=False).encode()) < rpc.LIMIT


def test_watch_update_stays_in_place_and_does_not_replay_before_a_steer():
    rows = [
        ("user", "first", {"entryId": "u"}),
        ("tool", "old", {"entryId": "before"}),
        ("user", "second", {"entryId": "steer"}),
        ("tool", "partial", {"entryId": "command"}),
        ("progress", "after", {"entryId": "after"}),
        ("tool", "old", {"entryId": "before", "live": True}),
        ("tool", "complete", {"entryId": "command", "live": True}),
        ("tool", "new", {"entryId": "new", "live": True}),
    ]
    page = projects.progress("running", rows)
    assert [r["text"] for r in page["live"]] == ["complete", "after", "new"]


async def test_acp_workspace_change_preserves_receipts_but_removes_out_of_scope_access(
    machine, tmp_path, monkeypatch
):
    root = tmp_path / "work"
    repo = root / "repo"
    repo.mkdir(parents=True)
    other = root / "other"
    other.mkdir()
    machine.cfg.agents["bot"].runner = Runner(kind="acp", adapter="pi")
    monkeypatch.setattr(development, "native_client", lambda *_: "pi-acp")
    calls = []

    fake_acp(monkeypatch, calls)
    phone = device(machine, "phone")
    db = machine.store.db

    def configure(path):
        development.configure(machine, "phone", True, str(path))
        return phone.version()[1]["admin"]["developmentSources"][0]["id"]

    source = configure(repo)
    pid = (await phone.dispatch(browse(source)))["items"][0]["id"]
    create = browse(source, "create", project=pid, clientRequestId="first", text="one")
    share = (await phone.dispatch(create))["share"]
    await settle(machine, share)
    send = rpc.DevelopmentSend(share=share, text="two", clientRequestId="second")
    read = rpc.DevelopmentRead(share=share)
    await projects.dispatch(machine, "phone", send)
    await settle(machine, share)
    assert configure(root) == source
    assert (await phone.dispatch(create))["share"] == share
    assert (await projects.dispatch(machine, "phone", send))["state"] == "accepted"
    assert calls == ["one", "two"]
    assert len((await projects.dispatch(machine, "phone", read))["messages"]) == 4
    assert configure(other) == source
    assert "development" not in phone.version()[1]["admin"]
    with pytest.raises(PermissionError):
        await projects.dispatch(machine, "phone", read)
    assert pid not in [i["id"] for i in (await phone.dispatch(browse(source)))["items"]]
    assert (await phone.dispatch(create))["state"] == "unknown"
    assert configure(root) == source
    assert len((await projects.dispatch(machine, "phone", read))["messages"]) == 4
    assert db.execute("SELECT count(*) FROM session_receipts").fetchone()[0] == 1
    assert calls == ["one", "two"]


async def test_codex_steer_preview_tracks_ack_echo_and_turn_not_later_tool_output():
    client = Codex({"native": "thread"})

    def event(method, **params):
        client.event({"method": method, "params": {"threadId": "thread", **params}})

    event("turn/started", turn={"id": "turn-1"})
    turns = []

    async def rpc_call(method, **params):
        if method == "turn/steer":
            return {"turnId": "turn-1"}
        if method == "thread/turns/list":
            return {"data": turns}
        assert method == "thread/queue/list"
        return {"data": [{"id": "ordinary"}]}

    client.rpc = rpc_call
    for key in ("a", "b"):
        assert await client.send("running", "相同输入", key, lambda: None) == "steered"
    queue, steers = await client.pending_inputs()
    assert len(queue) == 1
    assert [i["clientRequestId"] for i in steers] == ["a", "b"]

    def message(key):
        return {
            "type": "userMessage",
            "id": "row-" + key,
            "clientId": key,
            "content": [{"type": "text", "text": "相同输入"}],
        }

    turns.append(
        {"id": "turn-1", "status": "inProgress", "items": [message("desktop"), message("a")]}
    )
    await client.read("running")
    assert client.steer_pending() == [{"text": "相同输入", "clientRequestId": "b"}]
    event("item/started", turnId="turn-1", item=message("b"))
    await client.read("running")
    assert not client.steer_pending()
    await client.send("running", "unseen", "last", lambda: None)
    event("turn/completed", turn={"id": "turn-1"})
    assert not client.steer_pending()
    event("turn/started", turn={"id": "turn-2"})
    await client.send("running", "new", "fresh", lambda: None)
    event("turn/completed", turn={"id": "turn-1"})
    assert client.steer_pending()[0]["text"] == "new"
    event("turn/started", turn={"id": "turn-3"})
    assert not client.steer_pending()


async def test_opencode_native_input_snapshot_uses_one_inbox_and_ignores_control_items():
    client = OpenCode({"native": "ses_inputs"})
    calls = []

    async def get(path):
        calls.append(path)
        return {
            "data": [
                {
                    "type": "user",
                    "delivery": "steer",
                    "id": "msg_a",
                    "payload": {"text": "first", "private": "secret"},
                },
                {"type": "user", "delivery": "queue", "id": "msg_q", "payload": {"text": "later"}},
                {"type": "user", "delivery": "steer", "id": "msg_b", "payload": {"text": "second"}},
                {"type": "compact", "delivery": "steer", "payload": {"text": "ignored"}},
                {"type": "system", "delivery": "queue", "payload": {"text": "ignored"}},
            ]
        }

    client.get = get
    queued, steers = await client.pending_inputs()
    assert [i["id"] for i in queued] == ["msg_q"]
    assert steers == [
        {"text": "first", "clientRequestId": "a"},
        {"text": "second", "clientRequestId": "b"},
    ]
    assert calls == ["/api/session/ses_inputs/inbox"]


async def test_phone_projects_each_pending_mode_without_merging_or_replaying(
    machine, shared, monkeypatch
):
    share, calls = shared
    phone = device(machine, "phone")
    preview = "检查部署" * 300
    queued = [{"payload": {"text": str(i)}, "id": "msg_" + str(i)} for i in range(10)]
    steers = [{"text": "first"}, {"text": preview, "private": "never on phone"}]

    async def inputs(self):
        return queued, steers

    monkeypatch.setattr(projects.PROVIDERS["codex"], "pending_inputs", inputs, raising=False)
    req = rpc.Request(jsonrpc="2.0", id="test", method="development.read", params={"share": share})
    page = await phone.dispatch(req)
    assert page["queued"] == 10 and len(page["queue"]) == 8
    assert page["queue"][-1]["text"] == "9" and page["steerPending"] == 2
    assert page["steerPreview"] == preview[:499] + "…"
    assert "never on phone" not in json.dumps(page)
    assert not calls
    steers.clear()
    page = await phone.dispatch(req)
    assert not page.get("steerPending") and "steerPreview" not in page
    assert page["queued"] == 10


async def test_codex_queue_count_and_last_item_include_following_pages():
    client = Codex({"native": "thread"})

    async def rpc_call(method, **params):
        assert method == "thread/queue/list"
        if params.get("cursor") == "more":
            return {"data": [{"id": "last"}]}
        return {"data": [{"id": "first"}], "nextCursor": "more"}

    client.rpc = rpc_call
    queue, _ = await client.pending_inputs()
    assert [item["id"] for item in queue] == ["first", "last"]


async def test_opencode_session_timestamp_invalidates_active_phone_view(tmp_path):
    client = OpenCode({"native": "ses_live", "directory": str(tmp_path)})
    updated = 1

    async def get(path):
        assert path == client.path
        return {
            "id": client.ident,
            "location": {"directory": str(tmp_path)},
            "time": {"updated": updated},
        }

    client.get = get
    await client.verify_project()
    first = client.live_revision
    await client.verify_project()
    assert client.live_revision == first
    updated += 1
    await client.verify_project()
    assert client.live_revision != first
