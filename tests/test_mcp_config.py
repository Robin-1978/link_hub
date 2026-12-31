import json
import sys

from link_node.mcp_config import install, install_codex, install_opencode

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


def profile(tmp_path):
    home = tmp_path / "node"
    home.mkdir()
    (home / "mcp-codex.json").write_text('{"socket":"node.sock"}\n', encoding="utf-8")
    return home


def test_codex_global_install_is_idempotent_and_keeps_existing_config(tmp_path):
    home = profile(tmp_path)
    config = tmp_path / "config.toml"
    config.write_text('[mcp_servers.other]\ncommand = "other"\n', encoding="utf-8")

    path, status = install_codex(home, "codex", config)
    assert path == config and status == "updated"
    content = config.read_text(encoding="utf-8")
    assert "[mcp_servers.other]" in content
    assert "[mcp_servers.link]" in content

    path, status = install_codex(home, "codex", config)
    assert path == config and status == "existing"
    assert (tmp_path / "config.toml.bak-link-mcp").exists()


def test_codex_install_migrates_legacy_python_link_server(tmp_path):
    home = profile(tmp_path)
    config = tmp_path / "config.toml"
    config.write_text(
        "[mcp_servers.link]\n"
        "enabled = true\n"
        'command = "/usr/bin/python"\n'
        'args = ["/opt/link_mcp/__main__.py", "old.json"]\n'
        '\n[mcp_servers.other]\ncommand = "other"\n',
        encoding="utf-8",
    )

    path, status = install_codex(home, "codex", config)
    assert path == config and status == "updated"
    content = config.read_text(encoding="utf-8")
    servers = tomllib.loads(content)["mcp_servers"]
    assert servers["link"]["enabled"]
    assert servers["link"]["command"] != "/usr/bin/python"
    assert servers["link"]["args"][-1] == str((home / "mcp-codex.json").resolve())
    assert "/opt/link_mcp/__main__.py" not in servers["link"]["args"]
    assert servers["other"]["command"] == "other"


def test_opencode_global_install_writes_one_local_server(tmp_path):
    home = profile(tmp_path)
    config = tmp_path / "opencode.jsonc"
    config.write_text('{\n  "shell": "/bin/bash"\n}\n', encoding="utf-8")

    path, status = install_opencode(home, "codex", config)
    assert path == config and status == "updated"
    data = json.loads(config.read_text(encoding="utf-8"))
    assert data["mcp"]["servers"]["link"]["type"] == "local"
    assert data["mcp"]["servers"]["link"]["command"]
    assert data["mcp"]["servers"]["link"]["command"][-1].endswith("mcp-codex.json")
    assert data["mcp"]["servers"]["link"]["protocol"] == "2026-07-28"


def test_opencode_install_adds_protocol_to_existing_link_server(tmp_path):
    home = profile(tmp_path)
    config = tmp_path / "opencode.jsonc"
    config.write_text(
        "{\n"
        "  // keep this comment\n"
        '  "shell": "/bin/bash",\n'
        '  "mcp": {\n'
        '    "servers": {\n'
        '      "other": {\n'
        '        "type": "local",\n'
        '        "command": ["other"]\n'
        "      },\n"
        '      "link": {\n'
        '        "type": "local",\n'
        '        "command": ["/opt/link_mcp", "mcp-codex.json"] // keep inline\n'
        "      }\n"
        "    }\n"
        "  }\n"
        "}\n",
        encoding="utf-8",
    )

    path, status = install_opencode(home, "codex", config)
    assert path == config and status == "updated"
    content = config.read_text(encoding="utf-8")
    assert "// keep this comment" in content
    assert "// keep inline" in content
    assert '"other"' in content
    assert '"protocol": "2026-07-28"' in content
    link = content[content.index('"link"') :]
    assert '"protocol": "2026-07-28"' in link

    path, status = install_opencode(home, "codex", config)
    assert path == config and status == "existing"
    assert config.read_text(encoding="utf-8") == content


def test_all_uses_the_opencode_identity_when_available(tmp_path):
    home = profile(tmp_path)
    (home / "mcp-opencode.json").write_text('{"socket":"node.sock"}\n', encoding="utf-8")
    config = tmp_path / "opencode.jsonc"

    path, status = install_opencode(home, "opencode", config)
    assert path == config and status == "installed"
    data = json.loads(config.read_text(encoding="utf-8"))
    assert data["mcp"]["servers"]["link"]["command"][-1].endswith("mcp-opencode.json")


def test_config_path_is_only_allowed_for_one_client(tmp_path):
    home = profile(tmp_path)
    config = tmp_path / "config.toml"
    try:
        install(home, "codex", "all", config)
    except ValueError as exc:
        assert "--config" in str(exc)
    else:
        raise AssertionError("all clients must not share one config path")


def test_jsonc_preserves_other_server_and_inserts_link(tmp_path):
    home = profile(tmp_path)
    path = tmp_path / "client.jsonc"
    other = '{"type":"local","command":["example","mcp-codex.json"]}'
    path.write_text('{"mcp":{"servers":{"other":' + other + ", // trailing\n}}}")
    assert install_opencode(home, "codex", path)[1] == "updated"
    data = path.read_text()
    assert other in data and "// trailing" in data and '"link":' in data
    assert install_opencode(home, "codex", path)[1] == "existing"
    path.write_text('{"mcp": {"enabled":true}}')
    assert install_opencode(home, "codex", path)[1] == "updated"
    mcp = json.loads(path.read_text())["mcp"]
    assert mcp["enabled"] and mcp["servers"]["link"]["command"]


def test_jsonc_nonlocal_link_is_not_overwritten(tmp_path):
    import pytest

    home = profile(tmp_path)
    path = tmp_path / "client.jsonc"
    before = '{"mcp":{"servers":{"link":{"type":"remote"}}}}'
    path.write_text(before)
    with pytest.raises(ValueError):
        install_opencode(home, "codex", path)
    assert path.read_text() == before
