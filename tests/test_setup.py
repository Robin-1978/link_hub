import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from test_console import client, wait

from link_node import development, owner_cli
from link_node.__main__ import Node, bootstrap_node
from link_node.config import Config
from link_node.local import console_ready, node_lock
from link_node.version import NODE_VERSION


async def test_setup_connects_the_selected_client_and_reports_runtime(monkeypatch):
    with TemporaryDirectory() as root:
        home = Path(root) / "setup"
        await bootstrap_node(home, "setup", ["first", "second"], "owner")
        node = Node(home)
        assert not development.agents(node.cfg)
        with node_lock(home):
            server = asyncio.create_task(node.run(0))
            try:
                await wait(lambda: console_ready(home))
                status = await owner_cli.call(home, "status")
                assert status["version"] == NODE_VERSION and status["healthy"]
                async with client(node) as web:
                    response = await web.get("/link-hub-mark.svg")
                    assert response.status == 200 and b"<svg" in await response.read()
                monkeypatch.setattr(development, "native_client", lambda *_: None)
                with pytest.raises(ValueError, match="未找到"):
                    await owner_cli.call(home, "connect-client", name="first", client="codex")
                assert not node.cfg.agents["first"].runner
                monkeypatch.setattr(development, "native_client", lambda *_: "/demo/codex")
                await owner_cli.call(home, "connect-client", name="first", client="codex")
                assert node.cfg.agents["first"].runner.kind == "codex"
                assert node.cfg.agents["first"].chatFrom == ["setup/owner"]
                assert not node.workers["first"].done()
                with pytest.raises(ValueError, match="first"):
                    await owner_cli.call(home, "connect-client", name="second", client="codex")
                assert Config.model_validate_json((home / "node.json").read_bytes()) == node.cfg
                assert development.agents(node.cfg) == {"codex": "first"}
            finally:
                server.cancel()
                await asyncio.gather(server, return_exceptions=True)
            assert all(job.done() for job in node.workers.values())


@pytest.mark.parametrize("already_bound", [False, True])
async def test_connect_with_workspace_before_or_after_binding(tmp_path, monkeypatch, already_bound):
    import json

    from link_node.device_api import Session

    home = tmp_path / "setup"
    root = tmp_path / "work"
    root.mkdir()
    await bootstrap_node(home, "lab", ["first"], "owner")
    node = Node(home)
    monkeypatch.setattr(development, "native_client", lambda *_: "pi-acp")

    def bind():
        db = node.store.db
        with db:
            db.execute(
                """INSERT INTO devices(id,owner,owner_pin,certificate,slot,writable,created,admin)
                   VALUES('phone','owner',X'01',X'02','one',1,1,1)"""
            )

    def payload(path):
        return json.dumps({"name": "first", "client": "pi", "workspace": str(path)}).encode()

    try:
        monkeypatch.setattr(node, "start_worker", lambda name: None)
        if already_bound:
            bind()
        with pytest.raises(ValueError, match="工作区|数据目录"):
            await node.management.local_action("connect-client", payload(home))
        assert node.cfg.agents["first"].runner is None
        await node.management.local_action("connect-client", payload(root))
        if not already_bound:
            bind()
        node.store.db.close()
        node = Node(home)
        phone = Session(node, {"id": "phone", "owner": "owner", "admin": True, "writable": True})
        snap = phone.version()[1]
        assert str(root) not in json.dumps(snap)
        (source,) = snap["admin"]["developmentSources"]
        assert source["workspace"]
        assert node.management.owner_snapshot()["devices"]["bindings"][0]["workspace"]
        result = await phone.reply(
            {
                "jsonrpc": "2.0",
                "id": "a",
                "method": "development.list",
                "params": {"source": source["id"]},
            }
        )
        assert result["result"]["items"][0]["title"] == "work"
        assert "error" in await phone.reply(
            {
                "jsonrpc": "2.0",
                "id": "b",
                "method": "admin.action",
                "params": {
                    "operation": "enable-development",
                    "data": {"device": "phone", "workspace": str(home)},
                },
            }
        )
    finally:
        node.store.db.close()


async def test_dead_worker_keeps_other_agents_and_control_socket_available(tmp_path, monkeypatch):
    from link_node.config import Runner

    home = tmp_path / "local"
    await bootstrap_node(home, "local", ["first", "second"], "owner")
    node = Node(home)
    for name in ("first", "second"):
        node.cfg.agents[name].runner = Runner(kind="json", argv=["fixture"])

    async def worker(node, name, runner):
        if name == "first":
            raise RuntimeError("simulated unexpected exit")
        await asyncio.Future()

    monkeypatch.setattr("link_node.__main__.worker", worker)
    server = asyncio.create_task(node.run(0))
    try:
        await wait(lambda: "second" in node.workers and "first" not in node.workers)
        status = await owner_cli.call(home, "status")
        assert status["healthy"]
        assert status["agents"]["first"]["state"] == "unavailable"
        assert status["agents"]["second"]["state"] == "idle"
        assert not server.done() and not node.workers["second"].done()
    finally:
        server.cancel()
        await asyncio.gather(server, return_exceptions=True)


async def test_setup_and_doctor_are_repeatable_and_keep_directory_authority_local(tmp_path, monkeypatch):
    import argparse
    import json
    import sys

    from link_node import onboarding
    from link_node.__main__ import serve

    home = tmp_path / "box"
    repo = tmp_path / "repo"
    repo.mkdir()
    workspace = tmp_path / "mobile"
    workspace.mkdir()
    parser = argparse.ArgumentParser()
    onboarding.register(parser.add_subparsers(dest="operation"))
    args = parser.parse_args(["setup", str(home), "box", "--client", "pi", "--workspace", str(workspace),
                             "--project", str(repo)])
    assert (await onboarding.doctor(home))["next"] == ["setup"]
    monkeypatch.setattr(development, "native_client", lambda *_: sys.executable)
    server = asyncio.create_task(onboarding.setup(home, args, Node, serve))
    try:
        def bound():
            if not (home / "node.json").exists():
                return False
            agent = Config.model_validate_json((home / "node.json").read_bytes()).agents["pi"]
            return agent.runner and agent.runner.projectDirectory == str(repo.resolve())

        await wait(bound)
        info = await onboarding.doctor(home)
        assert info["healthy"] and info["hub"] == "local"
        assert info["agents"]["pi"]["project"] == info["agents"]["pi"]["workspace"] == "ready"
        config = (home / "node.json").read_bytes()
        assert str(tmp_path) not in json.dumps(info)
        assert Config.model_validate_json(config).agents["pi"].token not in str(info)
        await onboarding.setup(home, args, Node, serve)
        assert (home / "node.json").read_bytes() == config
        args.project = workspace
        with pytest.raises(ValueError, match="bind-project"):
            await onboarding.setup(home, args, Node, serve)
        repo.rename(tmp_path / "old")
        assert (await onboarding.doctor(home))["agents"]["pi"]["project"] == "missing"
        await owner_cli.call(home, "bind-project", name="pi", directory=None)
        assert (await onboarding.doctor(home))["agents"]["pi"]["project"] == "isolated"
    finally:
        server.cancel()
        await asyncio.gather(server,return_exceptions=True)
    assert not (await onboarding.doctor(home))["healthy"]
