"""Preflight and HTTPS readiness checks for the same relay that accepts device sockets."""

import asyncio
import json
import ssl
import sys

import aiohttp
import pytest

from link_hub.__main__ import run
from link_node.config import initialize


@pytest.mark.parametrize(
    "extra",
    [
        {"host": "0.0.0.0"},
        {"port": 70000},
        {"port": True},
        {"key": "key.pem"},
        {"pairs": ["ab"]},
        {"pairs": [["a", "unknown"]]},
        {"tokens": {"a": "x" * 40, "b": "x" * 40}},
    ],
)
async def test_preflight_rejects_invalid_config(extra):
    with pytest.raises(ValueError):
        await run({"tokens": {"a": "a" * 40, "b": "b" * 40}, **extra}, check=True)


async def test_installed_entrypoint_checks_tls_and_serves_health(tmp_path, unused_tcp_port):
    home = tmp_path / "localhost"
    initialize(home, "localhost", ["agent"])
    cert = home / "localhost.crt"
    config = {
        "port": unused_tcp_port,
        "tokens": {"east": "s" * 40},
        "cert": str(cert),
        "key": str(home / "node.key"),
    }
    path = tmp_path / "hub.json"
    path.write_text(json.dumps(config))
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "link_hub", "--check", str(path), stdout=asyncio.subprocess.PIPE
    )
    stdout, _ = await asyncio.wait_for(proc.communicate(), 10)
    assert proc.returncode == 0 and stdout.strip() == b"Link Hub configuration OK"
    job = asyncio.create_task(run(config))
    try:
        trust = ssl.create_default_context(cafile=cert)
        async with aiohttp.ClientSession() as client:
            url = f"https://localhost:{unused_tcp_port}"
            for _ in range(40):
                if job.done():
                    await job
                try:
                    async with client.get(url + "/healthz", ssl=trust) as response:
                        assert response.status == 200 and await response.text() == "ok\n"
                    break
                except aiohttp.ClientConnectorError:
                    await asyncio.sleep(0.05)
            else:
                pytest.fail("no HTTPS response from relay")
            async with client.ws_connect(url + "/link/east/west", ssl=trust) as ws:
                await ws.receive(timeout=3)
                assert ws.close_code == 1008
    finally:
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)
