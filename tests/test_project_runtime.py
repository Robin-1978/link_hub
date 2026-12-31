import asyncio

import pytest

from link_node.project_registry import PROVIDERS
from link_node.project_requests import Requests


class _Node:
    pass


class _Runtime:
    def __init__(self, grant):
        self.closed = False
        self.grant = grant


class _NativeProvider:
    # Marker used by Requests to require the shared watcher runtime.
    async def watch(self, _items):
        await asyncio.Future()


@pytest.mark.asyncio
async def test_native_project_operations_share_one_runtime(monkeypatch):
    node = _Node()
    node.requests = None
    requests = Requests(node)
    node.requests = requests
    runtime = _Runtime({"id": "share-1", "provider": "fixture"})
    calls = []

    async def ensure(grant):
        calls.append(grant["id"])
        return runtime

    monkeypatch.setitem(PROVIDERS, "fixture", _NativeProvider)
    monkeypatch.setattr(requests, "ensure", ensure)
    grant = {"id": "share-1", "provider": "fixture"}

    async def operation(client):
        assert client is runtime
        await asyncio.sleep(0)
        return "ok"

    assert await requests.execute(grant, operation) == "ok"
    assert await requests.execute(grant, operation) == "ok"
    assert calls == ["share-1", "share-1"]


async def test_same_session_mutations_are_ordered_across_concurrent_commands(monkeypatch):
    from contextlib import asynccontextmanager

    class Provider(_Runtime):
        @asynccontextmanager
        async def connect(self):
            yield self

    monkeypatch.setitem(PROVIDERS, "fixture", Provider)
    requests = Requests(_Node())
    gate = asyncio.Event()
    seen = []

    async def operation(client):
        seen.append(client.grant["text"])
        if client.grant["text"] == "one":
            await gate.wait()

    def submit(key, text):
        grant = {"id": key, "provider": "fixture", "text": text}
        return asyncio.create_task(requests.execute(grant, operation, write=True))

    first = submit("a", "one")
    second = submit("a", "two")
    await asyncio.wait_for(submit("b", "other"), 1)
    assert seen == ["one", "other"]
    gate.set()
    await asyncio.gather(first, second)
    assert seen == ["one", "other", "two"]
