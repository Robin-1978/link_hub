"""OpenCode local-service discovery and CLI fallback."""

import asyncio
import base64
import json

from aiohttp import web

from link_node import opencode_adapter
from link_node.opencode_adapter import OpenCode


async def test_opencode_uses_loopback_service_before_cli(tmp_path, unused_tcp_port, monkeypatch):
    requests = []

    async def api(request):
        requests.append(request)
        expected = "Basic " + base64.b64encode(b"opencode:local-secret").decode()
        assert request.headers.get("Authorization") == expected
        return web.json_response({"data": {"ok": True}})

    app = web.Application()
    app.router.add_get("/api/test", api)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", unused_tcp_port)
    await site.start()
    service_file = tmp_path / "service.json"
    service_file.write_text(
        json.dumps(
            {"url": f"http://127.0.0.1:{unused_tcp_port}", "password": "local-secret"}
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("OPENCODE_SERVICE_FILE", str(service_file))

    async def cli(*args):  # pragma: no cover - a failure means the service was bypassed
        raise AssertionError(f"unexpected CLI fallback: {args}")

    monkeypatch.setattr(opencode_adapter, "cli", cli)
    client = OpenCode({"native": "ses_test"})
    try:
        async with client.connect():
            assert await client.get("/api/test") == {"ok": True}
    finally:
        await runner.cleanup()
    assert len(requests) == 1


async def test_opencode_rejects_remote_service_and_falls_back_to_cli(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    service_file = tmp_path / "service.json"
    service_file.write_text(
        json.dumps({"url": "https://example.invalid:28894", "password": "secret"}),
        encoding="utf-8",
    )
    monkeypatch.setenv("OPENCODE_SERVICE_FILE", str(service_file))
    calls = []

    async def cli(grant, *args):
        calls.append((grant, args))
        return {"data": {"fallback": True}}

    monkeypatch.setattr(opencode_adapter, "cli", cli)
    client = OpenCode({"native": "ses_test"})
    async with client.connect():
        assert await client.get("/api/test") == {"fallback": True}
    assert calls and calls[0][1] == ("api", "GET", "/api/test")


async def test_watch_status_does_not_trigger_cli_or_delay_an_approval(tmp_path, monkeypatch):
    async def cli(*_):
        raise AssertionError("status must not spawn a process")

    monkeypatch.setattr(opencode_adapter, "cli", cli)
    client = OpenCode({"native": "ses_visible", "directory": str(tmp_path)})

    async def get(path):
        if path == client.path:
            return {"id": client.ident, "location": {"directory": str(tmp_path)}}
        assert path.endswith(("/permission", "/form"))
        return []

    client.get = get

    class Service:
        async def request(self, method, path):
            assert client.ready.is_set() and method == "GET" and path == "/api/session/active"
            if self.working:
                return {"data": [client.ident]}
            raise OSError("service unavailable")

    service = Service()
    for available in (True, False, None):
        client.ready.clear()
        service.working = available
        client._service = service if available is not None else None
        job = asyncio.create_task(client.watch({}))
        try:
            await asyncio.wait_for(client.ready.wait(), 1)
            assert client.live_active is (True if available else None)
            assert not job.done()
        finally:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
