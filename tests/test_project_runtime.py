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
