import json

from link_node.mcp_config import install_codex, install_opencode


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


def test_all_uses_the_opencode_identity_when_available(tmp_path):
    home = profile(tmp_path)
    (home / "mcp-opencode.json").write_text('{"socket":"node.sock"}\n', encoding="utf-8")
    config = tmp_path / "opencode.jsonc"

    path, status = install_opencode(home, "opencode", config)
    assert path == config and status == "installed"
    data = json.loads(config.read_text(encoding="utf-8"))
    assert data["mcp"]["servers"]["link"]["command"][-1].endswith("mcp-opencode.json")
