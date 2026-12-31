"""Vendor-specific configuration and ACP launch contracts share one registry."""

import json
import sys
from contextlib import AsyncExitStack, closing
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters, stdio_client

from examples.demo import call
from link_mcp.adapters import CLIENTS, client_config
from link_mcp.agent_contract import AGENT_INSTRUCTIONS
from link_node.__main__ import Node, probe_acp
from link_node.adapters import ACP_COMMANDS, ADAPTER_REGISTRY
from link_node.config import Runner, initialize
from link_node.contacts import connect_local
from link_node.local import local_server

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


@pytest.mark.parametrize("client", CLIENTS)
def test_native_mcp_config(client, tmp_path):
    profile = tmp_path / ("agent 一.json" if sys.platform == "win32" else 'agent "one".json')
    profile.write_text(json.dumps({"token": "private-test-only"}))
    snippet = client_config(client, profile)
    assert "private-test-only" not in snippet
    if client == "codex":
        server = tomllib.loads(snippet)["mcp_servers"]["link"]
    elif client == "opencode":
        local = json.loads(snippet)["mcp"]["servers"]["link"]
        assert local["type"] == "local"
        assert local["protocol"] == "2026-07-28"
        command, *args = local["command"]
        server = {"command": command, "args": args}
    else:
        server = json.loads(snippet)["mcpServers"]["link"]
        if client == "claude":
            assert server["type"] == "stdio"
    if Path(server["command"]).name == "link_mcp":
        (config,) = server["args"]
    else:
        assert server["command"] == sys.executable
        script, config = server["args"]
        assert Path(script).is_absolute() and Path(script).is_file()
    assert Path(config) == profile


def test_agent_contract_is_host_visible_and_keeps_one_send_path():
    assert "Link Agent contract" in AGENT_INSTRUCTIONS
    assert "`send` is the only outbound entry point" in AGENT_INSTRUCTIONS
    assert "Do not disclose secrets" in AGENT_INSTRUCTIONS


async def test_opencode_projects_share_only_the_selected_identity(tmp_path):
    home = tmp_path / "node"
    initialize(home, "lab", ["app", "api"], human="owner")
    node = Node(home)
    with closing(node.store.db):
        connect_local(node, "owner", "app")
        node.store.send("lab/owner", "lab/app", "app only", "message")
        async with AsyncExitStack() as stack:
            await stack.enter_async_context(local_server(home, "lab", node.serve_client))
            for project, agent in [("one", "app"), ("two", "api"), ("three", "app")]:
                directory = tmp_path / project
                directory.mkdir()
                snippet = client_config("opencode", home / f"mcp-{agent}.json")
                cmd = json.loads(snippet)["mcp"]["servers"]["link"]["command"]
                params = StdioServerParameters(command=cmd[0], args=cmd[1:], cwd=str(directory))
                client = await stack.enter_async_context(Client(stdio_client(params)))
                assert (await call(client, "list_peers"))["self"] == f"lab/{agent}"
                inbox = (await call(client, "read_inbox"))["events"]
                assert [e["text"] for e in inbox] == (["app only"] if agent == "app" else [])
                if project == "one":
                    old = inbox[0]["threadId"]
                    sent = await call(client, "send", to="lab/owner", text="continue")
                    assert sent["threadId"] == old
                    new = await call(
                        client, "send", to="lab/owner", text="fresh", newThread=True
                    )
                    assert new["threadId"] != old
                elif project == "three":
                    page = await call(client, "list_threads", peer="lab/owner")
                    assert [t["title"] for t in page["threads"]] == ["fresh", "app only"]


@pytest.mark.parametrize(
    "client,command",
    [
        ("codex", ["codex-acp"]),
        ("claude", ["claude-agent-acp"]),
        ("cursor", ["cursor-agent", "acp"]),
        ("opencode", ["opencode", "acp"]),
        ("pi", ["pi-acp"]),
        ("grok-build", ["grok", "agent", "stdio"]),
    ],
)
def test_acp_presets(client, command):
    assert set(CLIENTS) <= set(ACP_COMMANDS)
    assert set(ADAPTER_REGISTRY) == set(ACP_COMMANDS)
    runner = Runner(kind="acp", adapter=client, auto=["check"])
    assert runner.command() == command
    runner.executable = "/opt/custom"
    assert runner.command() == ["/opt/custom", *command[1:]]


def test_registry_keeps_native_project_adapters_separate_from_generic_acp():
    assert ADAPTER_REGISTRY["codex"].project_provider == "codex"
    assert ADAPTER_REGISTRY["opencode"].project_provider == "opencode"
    assert ADAPTER_REGISTRY["claude"].project_provider == "claude"
    assert ADAPTER_REGISTRY["pi"].project_provider == "pi"
    assert ADAPTER_REGISTRY["pi"].protocol == "acp"


def test_bad_acp_configuration_fails_locally():
    for bad in [
        {"adapter": "unsupported"},
        {"adapter": "codex", "argv": ["alternate"]},
        {"executable": "alternate"},
        {},
    ]:
        with pytest.raises(ValueError):
            Runner(kind="acp", auto=["check"], **bad)


def test_legacy_runner_timeout_is_discarded_at_config_boundary():
    runner = Runner(kind="acp", adapter="codex", auto=["check"], timeout=120)
    assert not hasattr(runner, "timeout")


async def test_probe_only_initializes():
    script = """import json,sys
request=json.loads(input())
assert request['method']=='initialize'
print(json.dumps({'jsonrpc':'2.0','id':1,'result':{'protocolVersion':1,
    'agentInfo':{'name':'fixture','version':'1.2'},'authMethods':[{'id':'cli'}]}}),flush=True)
"""
    info = await probe_acp([sys.executable, "-c", script])
    assert info["protocolVersion"] == 1 and info["agent"] == "fixture"
    assert info["authMethods"] == ["cli"]
    with pytest.raises(ValueError, match="unsupported ACP"):
        await probe_acp(
            [sys.executable, "-c", script.replace("'protocolVersion':1", "'protocolVersion':2")]
        )
