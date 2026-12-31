"""Install one Node Agent's Link MCP into native client user configuration."""

import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path


def _link_command(profile):
    # A release may be installed outside PATH, or follow a stable current symlink.
    sibling = Path(sys.executable).with_name("link_mcp.exe" if os.name == "nt" else "link_mcp")
    executable = str(sibling) if sibling.is_file() else shutil.which("link_mcp")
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
            lambda _: f"command = {json.dumps(command)}",
            section,
            count=1,
        )
        replacement = re.sub(
            r"(?m)^args\s*=.*$",
            lambda _: f"args = {json.dumps(args)}",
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


def _skip_jsonc_space(text, index):
    while index < len(text):
        if text[index] in " \t\r\n":
            index += 1
        elif text.startswith("//", index):
            newline = text.find("\n", index + 2)
            index = len(text) if newline < 0 else newline + 1
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            index = len(text) if end < 0 else end + 2
        else:
            break
    return index


def _string_end(text, start):
    index = start + 1
    while index < len(text):
        if text[index] == "\\":
            index += 2
        elif text[index] == '"':
            return index + 1
        else:
            index += 1
    raise ValueError("invalid JSONC string")


def _value_end(text, start):
    if start >= len(text):
        raise ValueError("invalid JSONC value")
    if text[start] == '"':
        return _string_end(text, start)
    if text[start] in "[{":
        opening = text[start]
        closing = "}" if opening == "{" else "]"
        depth = 0
        index = start
        while index < len(text):
            if text[index] == '"':
                index = _string_end(text, index)
                continue
            if text.startswith("//", index):
                newline = text.find("\n", index + 2)
                index = len(text) if newline < 0 else newline + 1
                continue
            if text.startswith("/*", index):
                end = text.find("*/", index + 2)
                index = len(text) if end < 0 else end + 2
                continue
            if text[index] == opening:
                depth += 1
            elif text[index] == closing:
                depth -= 1
                if depth == 0:
                    return index + 1
            index += 1
        raise ValueError("invalid JSONC value")
    index = start
    while index < len(text) and text[index] not in ",}] \t\r\n/":
        index += 1
    if index == start:
        raise ValueError("invalid JSONC value")
    return index


def _object_members(text, start):
    if start >= len(text) or text[start] != "{":
        raise ValueError("expected JSONC object")
    close = _value_end(text, start) - 1
    members = []
    index = _skip_jsonc_space(text, start + 1)
    while index < close:
        if text[index] == "}":
            break
        if text[index] != '"':
            raise ValueError("invalid JSONC object key")
        key_end = _string_end(text, index)
        key = json.loads(text[index:key_end])
        index = _skip_jsonc_space(text, key_end)
        if index >= close or text[index] != ":":
            raise ValueError("invalid JSONC object member")
        value_start = _skip_jsonc_space(text, index + 1)
        value_end = _value_end(text, value_start)
        members.append((key, value_start, value_end))
        index = _skip_jsonc_space(text, value_end)
        if index < close and text[index] == ",":
            index = _skip_jsonc_space(text, index + 1)
    return close, members


def _put_member(text, start, key, value):
    """Change a single JSONC member, leaving sibling text and comments intact."""
    close, members = _object_members(text, start)
    for name, a, b in members:
        if name == key:
            return text[:a] + json.dumps(value) + text[b:]
    insert = members[-1][2] if members else start + 1
    separator = ", " if members else ""
    return text[:insert] + separator + json.dumps(key) + ": " + json.dumps(value) + text[insert:]


def _link_settings(text, local):
    start = _skip_jsonc_space(text, 0)
    for key, value in (
        ("mcp", {"servers": {"link": local}}),
        ("servers", {"link": local}),
        ("link", local),
    ):
        _, members = _object_members(text, start)
        found = [a for k, a, _ in members if k == key]
        if not found:
            return _put_member(text, start, key, value)
        if len(found) != 1:
            raise ValueError(f"duplicate OpenCode setting: {key}")
        start = found[0]
    # Only update Link, even if another server uses a similarly named profile.
    fields = {key: (a, b) for key, a, b in _object_members(text, start)[1]}
    if "type" in fields and json.loads(text[slice(*fields["type"])]) != "local":
        raise ValueError("OpenCode already has a non-local server named link")
    for key, value in local.items():
        text = _put_member(text, start, key, value)
    return text


def install_opencode(home, agent, path=None):
    profile = _profile(home, agent)
    command, args = _link_command(profile)
    path = Path(path or Path.home() / ".config" / "opencode" / "opencode.jsonc")
    current = path.read_text(encoding="utf-8") if path.exists() else "{}\n"
    local = {"type": "local", "command": [command, *args], "protocol": "2026-07-28"}
    content = _link_settings(current, local)
    if content == current:
        return path, "existing"
    return path, _write(path, content)


def install(home, agent, client, config=None):
    if client == "codex":
        return [install_codex(home, agent, config)]
    if client == "opencode":
        return [install_opencode(home, agent, config)]
    if config is not None:
        raise ValueError("--config requires --client codex or --client opencode")
    opencode_agent = (
        "opencode" if (Path(home).expanduser() / "mcp-opencode.json").is_file() else agent
    )
    return [install_codex(home, agent), install_opencode(home, opencode_agent)]
