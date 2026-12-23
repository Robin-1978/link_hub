from types import SimpleNamespace

import pytest

from examples import api_agent


class Client:
    def __init__(self):
        self.calls = []

    async def list_tools(self):
        return SimpleNamespace(
            tools=[
                SimpleNamespace(
                    name="request_task", description="lookup", input_schema={"type": "object"}
                )
            ]
        )

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        return SimpleNamespace(is_error=False, structured_content={"reply": {"text": "demo-code"}})


def call(name="request_task"):
    return {"id": "call1", "function": {"name": name, "arguments": '{"text":"request code"}'}}


async def test_invalid_arguments_are_never_executed(monkeypatch):
    def chat(model, port, messages, tools):
        if messages[-1]["role"] == "user":
            invalid = call()
            invalid["function"]["arguments"] = "{oops"
            return {"role": "assistant", "tool_calls": [invalid]}
        if "error" in messages[-1]["content"]:
            return {"role": "assistant", "tool_calls": [call()]}
        return {"role": "assistant", "content": "confirmed"}

    client = Client()
    monkeypatch.setattr(api_agent, "chat", chat)
    assert await api_agent.review(client, "local", 1, "check") == "confirmed"
    assert client.calls == [("request_task", {"text": "request code"})]


async def test_tool_results_are_returned_to_model(monkeypatch):
    def chat(model, port, messages, tools):
        assert tools[0]["function"]["name"] == "request_task"
        if messages[-1]["role"] == "tool":
            assert messages[-1]["tool_call_id"] == "call1"
            assert "demo-code" in messages[-1]["content"]
            return {"role": "assistant", "content": "demo-code"}
        return {"role": "assistant", "tool_calls": [call()]}

    monkeypatch.setattr(api_agent, "chat", chat)
    client = Client()
    assert await api_agent.review(client, "local", 1, "check") == "demo-code"
    assert client.calls == [("request_task", {"text": "request code"})]


@pytest.mark.parametrize(
    ("calls", "total"), [([call("shell")], 0), ([call()], 6), ([call()] * 3, 8)]
)
async def test_tool_allowlist_and_limits(monkeypatch, calls, total):
    monkeypatch.setattr(api_agent, "chat", lambda *args: {"tool_calls": calls})
    client = Client()
    with pytest.raises((ValueError, RuntimeError)):
        await api_agent.review(client, "local", 1, "check")
    assert len(client.calls) == total
