import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from link_node import development, owner_cli
from link_node.__main__ import Node, bootstrap_node
from link_node.config import Config
from link_node.local import console_ready, node_lock
from link_node.version import NODE_VERSION
from test_console import client, wait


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
