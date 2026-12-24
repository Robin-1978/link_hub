"""Vendor-specific configuration and ACP launch contracts use the same four names."""

import json
import sys
from pathlib import Path

import pytest

from link_mcp.adapters import CLIENTS, client_config
from link_node.__main__ import probe_acp
from link_node.adapters import ACP_COMMANDS
from link_node.config import Runner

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
        command, *args = local["command"]
        server = {"command": command, "args": args}
    else:
        server = json.loads(snippet)["mcpServers"]["link"]
        if client == "claude":
            assert server["type"] == "stdio"
    assert server["command"] == sys.executable
    script, config = server["args"]
    assert Path(script).is_absolute() and Path(script).is_file()
    assert Path(config) == profile


@pytest.mark.parametrize(
    "client,command",
    [
        ("codex", ["codex-acp"]),
        ("claude", ["claude-agent-acp"]),
        ("cursor", ["cursor-agent", "acp"]),
        ("opencode", ["opencode", "acp"]),
    ],
)
def test_acp_presets(client, command):
    assert set(CLIENTS) == set(ACP_COMMANDS)
    runner = Runner(kind="acp", adapter=client, auto=["check"])
    assert runner.command() == command
    runner.executable = "/opt/custom"
    assert runner.command() == ["/opt/custom", *command[1:]]


def test_bad_acp_configuration_fails_locally():
    for bad in [
        {"adapter": "unsupported"},
        {"adapter": "codex", "argv": ["alternate"]},
        {"executable": "alternate"},
        {},
    ]:
        with pytest.raises(ValueError):
            Runner(kind="acp", auto=["check"], **bad)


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
