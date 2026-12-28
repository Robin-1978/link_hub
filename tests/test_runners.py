import asyncio
import os
import sys

import pytest

from link_node.config import Runner
from link_node.runners import invoke


def program(kind, script):
    return Runner(kind=kind, argv=[sys.executable, "-c", script], auto=["test"])


async def test_json_worker_receives_no_ambient_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("UNRELATED_TOKEN", "no")
    worker = program(
        "json",
        """import os,sys,json
assert "UNRELATED_TOKEN" not in os.environ
print(json.dumps({"text":json.load(sys.stdin)["text"]}))
""",
    )
    assert await invoke(worker, tmp_path, {"text": "a quote ' and newline\n"}) == {
        "text": "a quote ' and newline\n"
    }


async def test_codex_events(tmp_path):
    worker = program(
        "codex",
        """import sys,json
assert "--json" in sys.argv and "--skip-git-repo-check" in sys.argv
assert "--sandbox" not in sys.argv
sys.stdin.read()
print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":"yes"}}))
print(json.dumps({"type":"turn.completed"}))""",
    )
    assert await invoke(worker, tmp_path, {}) == {"text": "yes"}


async def test_acp_keeps_native_tools_for_chat_and_tasks(tmp_path):
    worker = program(
        "acp",
        """import sys,json
def read():
    return json.loads(input())
def emit(**payload):
    print(json.dumps({"jsonrpc":"2.0",**payload}),flush=True)
assert read()["method"]=="initialize"
emit(id=1,result={"protocolVersion":1})
new = read()
assert new["method"]=="session/new" and new["params"]["mcpServers"]==[]
emit(id=2,result={"sessionId":"s1"})
assert read()["method"]=="session/prompt"
emit(method="session/update",params={"sessionId":"s1","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"progress"}}})
emit(method="session/update",params={"sessionId":"s1","update":{"sessionUpdate":"tool_call"}})
emit(method="session/update",params={"sessionId":"other","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"private"}}})
emit(method="session/request_permission",id=100,params={})
assert read()["result"]["outcome"]["outcome"]=="cancelled"
emit(method="session/update",params={"sessionId":"s1","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"ok"}}})
emit(id=3,result={"stopReason":"end_turn"})
""",
    )
    assert await invoke(worker, tmp_path, {}) == {"text": "ok"}
    assert await invoke(worker, tmp_path, {"chat": {"text": "hello"}}) == {"text": "ok"}


async def test_acp_permission_callback_keeps_the_native_turn_alive(tmp_path):
    worker = program(
        "acp",
        """import sys,json
def read(): return json.loads(input())
def emit(**payload): print(json.dumps({"jsonrpc":"2.0",**payload}),flush=True)
assert read()["method"] == "initialize"
emit(id=1,result={"protocolVersion":1})
assert read()["method"] == "session/new"
emit(id=2,result={"sessionId":"s"})
assert read()["method"] == "session/prompt"
emit(method="session/request_permission",id=100,params={"toolCall":{"title":"shell"},"options":[
    {"optionId":"once","name":"允许一次","kind":"allow_once"},
    {"optionId":"deny","name":"拒绝","kind":"reject_once"}]})
assert read()["result"] == {"outcome":{"outcome":"selected","optionId":"once"}}
emit(method="session/update",params={"sessionId":"s","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"continued"}}})
emit(id=3,result={"stopReason":"end_turn"})
""",
    )

    async def allow(params):
        assert params["toolCall"]["title"] == "shell"
        return {"outcome": {"outcome": "selected", "optionId": "once"}}

    assert await invoke(worker, tmp_path, {}, on_permission=allow) == {"text": "continued"}


async def test_chat_preserves_native_codex_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("NATIVE_RUNNER_TEST", "yes")
    worker = program(
        "codex",
        """import os,sys,json
assert os.environ["NATIVE_RUNNER_TEST"] == "yes"
assert "LINK_CHAT_ONLY" not in os.environ
sys.stdin.read()
print(json.dumps({"type":"item.started","item":{"type":"command_execution"}}))
print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":"ignored"}}))
print(json.dumps({"type":"turn.completed"}))""",
    )
    assert await invoke(worker, tmp_path, {"chat": {"text": "hello"}}) == {"text": "ignored"}


async def test_native_runner_uses_the_user_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("NATIVE_DEFAULT", "yes")
    monkeypatch.setenv("NATIVE_HOME", os.environ.get("HOME") or os.environ["USERPROFILE"])
    worker = program(
        "acp",
        """import os,sys,json
assert os.environ["NATIVE_DEFAULT"] == "yes"
assert os.environ["HOME"] == os.environ["NATIVE_HOME"]
def read(): return json.loads(input())
def emit(**payload): print(json.dumps({"jsonrpc":"2.0",**payload}),flush=True)
assert read()["method"] == "initialize"
emit(id=1,result={"protocolVersion":1})
new=read(); assert new["method"] == "session/new"
emit(id=2,result={"sessionId":"s"})
assert read()["method"] == "session/prompt"
emit(method="session/update",params={"sessionId":"s","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"native"}}})
emit(id=3,result={"stopReason":"end_turn"})
""",
    )
    assert await invoke(worker, tmp_path, {}) == {"text": "native"}


async def test_restricted_native_runner_uses_private_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("NATIVE_SECRET", "must-not-enter")
    monkeypatch.setenv("NATIVE_HOME", "must-not-replace-private-home")
    worker = Runner(
        kind="acp",
        argv=[sys.executable, "-c", """import os,json
assert os.path.abspath(os.environ["HOME"]) == os.path.abspath(os.getcwd())
assert "NATIVE_SECRET" not in os.environ
assert os.environ["NATIVE_HOME"] == "must-not-replace-private-home"
assert os.environ["LINK_NODE_EXECUTION_MODE"] == "restricted"
def read(): return json.loads(input())
def emit(**payload): print(json.dumps({"jsonrpc":"2.0",**payload}),flush=True)
assert read()["method"] == "initialize"
emit(id=1,result={"protocolVersion":1})
new=read(); assert new["method"] == "session/new"
emit(id=2,result={"sessionId":"s"})
assert read()["method"] == "session/prompt"
emit(method="session/update",params={"sessionId":"s","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"restricted"}}})
emit(id=3,result={"stopReason":"end_turn"})
"""],
        executionMode="restricted",
        passEnv=["NATIVE_HOME", "HOME"],
        auto=["test"],
    )
    assert await invoke(worker, tmp_path, {}) == {"text": "restricted"}


async def test_timeout_stops_subprocess(tmp_path):
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(
            invoke(program("json", "import time; time.sleep(60)"), tmp_path, {}), 0.15
        )


async def test_invalid_worker_output(tmp_path):
    with pytest.raises(ValueError):
        await invoke(program("json", "print('invalid')"), tmp_path, {})


async def test_acp_abrupt_exit(tmp_path):
    with pytest.raises(ChildProcessError):
        await invoke(program("acp", "input()"), tmp_path, {})
