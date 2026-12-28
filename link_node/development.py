"""Local owner consent for native project discovery, per phone and installed client."""

import os
import shutil
from pathlib import Path

from .adapters import adapter_spec
from .events import new_id
from .projects import _device


def provider(agent):
    runner = agent.runner
    if agent.human or not runner:
        return None
    if runner.kind == "codex":
        return "codex"
    if runner.kind != "acp":
        return None
    if runner.adapter:
        return adapter_spec(runner.adapter).project_provider
    return {
        "codex-acp": "codex",
        "opencode": "opencode",
        "opencode-cli": "opencode",
        "claude-agent-acp": "claude",
        "pi-acp": "pi",
        "cursor-agent": "cursor",
        "grok": "grok-build",
    }.get(Path(runner.argv[0]).stem.lower())


def native_client(kind, runner):
    # An ACP wrapper is not a general-purpose native CLI. Windows installations may
    # have both a GUI opencode.exe and an explicitly configured opencode-cli.exe.
    command = runner.command()[0]
    if runner.adapter:
        path = Path(command)
        if path.is_absolute() and path.is_file():
            return str(path)
        resolved = shutil.which(command)
        if resolved:
            return resolved
    if Path(command).stem.lower() in (kind, kind + "-cli"):
        if Path(command).is_absolute() and Path(command).is_file():
            return command
    names = (
        ["opencode-cli.exe", "opencode.exe"] if os.name == "nt" and kind == "opencode" else [kind]
    )
    if kind == "opencode" and os.name != "nt":
        names.append(str(Path.home() / ".opencode/bin/opencode"))
    for name in names:
        executable = shutil.which(name)
        if executable and Path(executable).is_absolute():
            return executable


def agents(cfg):
    choices = {}
    for name, agent in cfg.agents.items():
        kind = provider(agent)
        if kind and (kind not in choices or name == kind):
            choices[kind] = name
    return choices


def configure(node, device, enabled, workspace=None):
    db = node.store.db
    device = _device(db, device)
    if not enabled:
        with db:
            db.execute("DELETE FROM development_sources WHERE device=?", (device,))
        return {"providers": []}
    if workspace:
        path = Path(workspace).expanduser()
        if not path.is_absolute() or not path.is_dir() or not path.resolve().name:
            raise ValueError("请输入工作区目录的绝对路径")
        workspace = str(path.resolve())
        if Path(workspace).is_relative_to(node.home.resolve()):
            raise ValueError("不能使用节点数据目录")
    selected = {}
    for kind, name in agents(node.cfg).items():
        executable = native_client(kind, node.cfg.agents[name].runner)
        if executable:
            selected[kind] = (name, executable, workspace or None)
    if not selected:
        raise ValueError("未找到可用的本机 Agent 客户端。请检查 Agent 的运行器和客户端路径")
    with db:
        for row in db.execute(
            "SELECT * FROM development_sources WHERE device=?", (device,)
        ).fetchall():
            if selected.get(row["provider"]) != (row["agent"], row["executable"], row["workspace"]):
                db.execute("DELETE FROM development_sources WHERE id=?", (row["id"],))
        for kind, (name, executable, root) in selected.items():
            db.execute(
                "INSERT OR IGNORE INTO development_sources VALUES(?,?,?,?,?,?)",
                (new_id(), device, name, kind, executable, root),
            )
    return {"providers": list(selected)}


def ensure_admin_sources(node, device):
    """Give a writable administrator binding the Node's native sources.

    The phone is a Node administrator, so it should not need a second
    identity-scoped "open development" switch. Existing explicit workspace
    grants are preserved. When no grant exists yet, discover the configured
    Codex and OpenCode clients with the default workspace policy.
    """
    db = node.store.db
    if db.execute(
        "SELECT 1 FROM development_sources WHERE device=? LIMIT 1", (device,)
    ).fetchone():
        return True
    try:
        configure(node, device, True)
    except (OSError, ValueError):
        return False
    return bool(
        db.execute(
            "SELECT 1 FROM development_sources WHERE device=? LIMIT 1", (device,)
        ).fetchone()
    )


def sources(db, device):
    result = []
    for row in db.execute(
        "SELECT id,agent,provider,workspace FROM development_sources WHERE device=?", (device,)
    ):
        item = dict(row)
        if item.pop("workspace"):
            item["workspace"] = True
        result.append(item)
    return result
