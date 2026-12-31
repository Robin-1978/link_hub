"""The loopback transport also runs in the POSIX suite, without relying on Windows mocks."""

import asyncio
import json
import os
import ssl
import subprocess
import sys
import time
from contextlib import suppress

import pytest

from link_mcp import __main__ as bridge
from link_node import local
from link_node.__main__ import Node
from link_node.config import initialize
from link_node.runners import Runner, invoke


async def test_loopback_authenticates_server_and_reloads_endpoint(tmp_path, monkeypatch):
    monkeypatch.setattr(local, "USE_LOOPBACK", True)
    monkeypatch.setattr(bridge, "USE_LOOPBACK", True)
    home, other = tmp_path / "one", tmp_path / "two"
    for path in [home, other]:
        initialize(path, "lab", ["bot"])
    profile = json.loads((home / "mcp-bot.json").read_bytes())
    endpoint = home / "node.sock"
    assert profile["socket"] == str(endpoint.resolve())
    node = Node(home)
    try:
        for _ in range(2):
            async with local.local_server(home, "lab", node.serve_client) as server:
                assert server.sockets[0].getsockname()[0] == "127.0.0.1"
                assert json.loads(endpoint.read_bytes()) == {
                    "node": "lab",
                    "port": server.sockets[0].getsockname()[1],
                }
                for token in [profile["token"], "wrong"]:
                    reader, writer = await bridge.open_local(endpoint)
                    try:
                        req = {"token": token, "method": "list_peers", "params": {}}
                        writer.write(json.dumps(req).encode() + b"\n")
                        await writer.drain()
                        reply = json.loads(await asyncio.wait_for(reader.readline(), 3))
                        if token == "wrong":
                            assert reply == {"error": "unauthorized"}
                        else:
                            assert reply["result"]["self"] == "lab/bot"
                    finally:
                        writer.close()
                        await writer.wait_closed()
                stale = other / "node.sock"
                stale.write_bytes(endpoint.read_bytes())
                with pytest.raises(ssl.SSLCertVerificationError):
                    await bridge.open_local(stale)
            assert not endpoint.exists()
    finally:
        node.store.db.close()


def test_cli_lock_and_stale_console(tmp_path):
    home = tmp_path / "私有 node"
    command = [sys.executable, "-m", "link_node"]
    subprocess.run([*command, "init", home, "lab", "bot", "--human", "owner"], check=True)
    local.require_private(home)
    start = [*command, "serve", home, "--web", "0"]
    identity = {p: p.read_bytes() for p in home.iterdir() if p.is_file()}

    def wait_console(node):
        deadline = time.monotonic() + 15
        while True:
            assert node.poll() is None and time.monotonic() < deadline
            with suppress(FileNotFoundError):
                if (home / "console.url").read_bytes().startswith(b"http://"):
                    assert local.console_ready(home)
                    return
            time.sleep(0.05)

    node = subprocess.Popen(start)
    try:
        wait_console(node)
        check = subprocess.run([*command, "console", home], capture_output=True, timeout=10, check=False)
        assert check.returncode == 0
        assert check.stdout.strip() == (home / "console.url").read_bytes().strip()
        other = subprocess.run(start, capture_output=True, timeout=10, check=False)
        assert other.returncode != 0 and b"already running" in other.stderr
    finally:
        if node.poll() is None:
            node.terminate()
        node.wait(timeout=10)
    with local.node_lock(home):
        pass
    (home / "console.url").write_text("stale")
    (home / "node.sock").touch()
    stale = subprocess.run([*command, "console", home], capture_output=True, timeout=10, check=False)
    assert stale.returncode != 0 and not stale.stdout
    if os.name == "nt":
        # Forced termination leaves a marker that must be replaced on restart.
        (home / "node.sock").write_bytes(b"stale")
        node = subprocess.Popen(start)
        try:
            wait_console(node)
            assert json.loads((home / "node.sock").read_bytes())["node"] == "lab"
            assert all(p.read_bytes() == data for p, data in identity.items())
        finally:
            if node.poll() is None:
                node.terminate()
            node.wait(timeout=10)


def test_bootstrap_creates_owner_and_agent_without_secrets_in_output(tmp_path):
    home = tmp_path / "fresh-node"
    command = [sys.executable, "-m", "link_node"]
    result = subprocess.run(
        [*command, "bootstrap", home, "lab", "opencode"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "token" not in result.stdout.lower()
    config = json.loads((home / "node.json").read_text())
    assert set(config["agents"]) == {"owner", "opencode"}
    assert config["agents"]["opencode"]["contacts"] == {"lab/owner": []}
    assert config["agents"]["owner"]["contacts"] == {"lab/opencode": []}
    assert not config.get("hub")


async def test_cancellation_stops_descendants(tmp_path):
    child = (
        "from pathlib import Path; import time; Path('ready').touch(); "
        "time.sleep(1); Path('leaked').touch()"
    )
    parent = (
        f"import subprocess,sys,time; subprocess.Popen([sys.executable, '-c', {child!r}]); "
        "time.sleep(30)"
    )
    runner = Runner(kind="json", auto=["check"], argv=[sys.executable, "-c", parent])
    task = asyncio.create_task(invoke(runner, tmp_path, {}))
    try:
        deadline = time.monotonic() + 10
        while not (tmp_path / "ready").exists():
            assert not task.done() and time.monotonic() < deadline
            await asyncio.sleep(0.02)
    finally:
        task.cancel()
        await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 5)
    await asyncio.sleep(1.1)
    assert not (tmp_path / "leaked").exists()


def test_existing_node_must_be_private(tmp_path):
    home = tmp_path / "node"
    initialize(home, "lab", ["bot"])
    local.require_private(home)
    if os.name == "nt":
        import win32security as security

        path = home / "dummy.txt"
        path.touch()
        sd = security.GetFileSecurity(str(path), security.DACL_SECURITY_INFORMATION)
        acl = sd.GetSecurityDescriptorDacl()
        everyone = security.ConvertStringSidToSid("S-1-1-0")
        acl.AddAccessAllowedAce(security.ACL_REVISION, 1, everyone)
        security.SetNamedSecurityInfo(
            str(path),
            security.SE_FILE_OBJECT,
            security.DACL_SECURITY_INFORMATION,
            None,
            None,
            acl,
            None,
        )
    else:
        home.chmod(0o755)
    with pytest.raises(PermissionError):
        local.require_private(home)
