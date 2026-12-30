"""Install one Node Agent's Link MCP into native client user configuration."""

import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path


def _link_command(profile):
    executable = shutil.which("link_mcp")
    if executable:
        return executable, [str(profile)]
    try:
        import link_mcp
    except ImportError as exc:
        raise ValueError("link_mcp is not installed for this Node user") from exc
    return os.fspath(Path(sys.executable)), [
        os.fspath(Path(link_mcp.__file__).with_name("__main__.py")),
        os.fspath(profile),
    ]


def _profile(home, agent):
    path = Path(home).expanduser().resolve() / f"mcp-{agent}.json"
    if not path.is_file():
        raise ValueError(f"missing Link MCP profile for {agent}")
    return path


def _write(path, content):
    path = Path(path).expanduser()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.exists():
        current = path.read_text(encoding="utf-8")
        if current == content:
            return "unchanged"
        backup = path.with_name(path.name + ".bak-link-mcp")
        if not backup.exists():
            backup.write_text(current, encoding="utf-8")
            os.chmod(backup, 0o600)
    else:
        current = ""
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent, text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return "installed" if not current else "updated"


def install_codex(home, agent, path=None):
    profile = _profile(home, agent)
    command, args = _link_command(profile)
    path = Path(path or Path.home() / ".codex" / "config.toml")
    current = path.read_text(encoding="utf-8") if path.exists() else ""
    if "[mcp_servers.link]" in current:
        marker = "[mcp_servers.link]"
        start = current.index(marker)
        match = re.search(r"^\[", current[start + len(marker) :], re.MULTILINE)
        end = start + len(marker) + match.start() if match else len(current)
        section = current[start:end]
        if "link_mcp" not in section:
            return path, "existing"
        replacement = re.sub(
            r"(?m)^command\s*=.*$",
            f"command = {json.dumps(command)}",
            section,
            count=1,
        )
        replacement = re.sub(
            r"(?m)^args\s*=.*$",
            f"args = {json.dumps(args)}",
            replacement,
            count=1,
        )
        if replacement == section:
            return path, "existing"
        return path, _write(path, current[:start] + replacement + current[end:])
    snippet = (
        "\n\n# Link Node MCP, installed by link_node install-mcp\n"
        "[mcp_servers.link]\n"
        f"command = {json.dumps(command)}\n"
        f"args = {json.dumps(args)}\n"
    )
    return path, _write(path, current.rstrip() + snippet)


def install_opencode(home, agent, path=None):
    profile = _profile(home, agent)
    command, args = _link_command(profile)
    path = Path(path or Path.home() / ".config" / "opencode" / "opencode.jsonc")
    current = path.read_text(encoding="utf-8") if path.exists() else "{}\n"
    if '"mcp"' in current:
        old_profile = '"' + str(Path(home).expanduser().resolve() / "mcp-codex.json") + '"'
        if old_profile in current and profile.name != "mcp-codex.json":
            return path, _write(path, current.replace(old_profile, json.dumps(str(profile))))
        return path, "existing"
    point = current.rfind("}")
    if point < 0:
        raise ValueError(f"invalid OpenCode config: {path}")
    prefix = current[:point].rstrip()
    comma = "," if prefix and not prefix.endswith("{") else ""
    local = {
        "type": "local",
        "command": [command, *args],
    }
    encoded = json.dumps(local, ensure_ascii=False, indent=2).replace("\n", "\n      ")
    addition = (
        '\n  "mcp": {\n'
        '    "servers": {\n'
        f'      "link": {encoded}\n'
        '    }\n'
        '  }\n'
    )
    content = prefix + comma + addition + current[point:]
    return path, _write(path, content)


def install(home, agent, client, config=None):
    if client == "codex":
        return [install_codex(home, agent, config)]
    if client == "opencode":
        return [install_opencode(home, agent, config)]
    if config is not None:
        raise ValueError("--config requires --client codex or --client opencode")
    opencode_agent = "opencode" if (Path(home).expanduser() / "mcp-opencode.json").is_file() else agent
    return [install_codex(home, agent), install_opencode(home, opencode_agent)]
