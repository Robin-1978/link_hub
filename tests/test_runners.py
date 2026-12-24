import asyncio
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
assert "--json" in sys.argv and "read-only" in sys.argv
sys.stdin.read()
print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":"yes"}}))
print(json.dumps({"type":"turn.completed"}))""",
    )
    assert await invoke(worker, tmp_path, {}) == {"text": "yes"}


async def test_acp_and_no_implicit_approval(tmp_path):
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
    with pytest.raises(ValueError, match="unexpected chat tool call"):
        await invoke(worker, tmp_path, {"chat": {"text": "hello"}})


async def test_chat_cannot_relay_codex_tool_results(tmp_path):
    worker = program(
        "codex",
        """import os,sys,json
assert os.environ["LINK_CHAT_ONLY"] == "1"
sys.stdin.read()
print(json.dumps({"type":"item.started","item":{"type":"command_execution"}}))
print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":"ignored"}}))
print(json.dumps({"type":"turn.completed"}))""",
    )
    with pytest.raises(ValueError, match="unexpected chat tool call"):
        await invoke(worker, tmp_path, {"chat": {"text": "hello"}})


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
