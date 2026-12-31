"""Local owner consent for native project discovery, per phone and installed client."""

import os
import shutil
from pathlib import Path

from .adapters import adapter_spec
from .config import Config, Runner
from .contacts import editable, prune_collaborations
from .events import new_id
from .local import save
from .projects import _device
from .sessions import prune_sessions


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
    if runner.adapter and kind != "codex":
        path = Path(command)
        if path.is_absolute() and path.is_file():
            return str(path)
        resolved = shutil.which(command)
        if resolved:
            return resolved
        if kind != "opencode":
            return shutil.which(str(Path.home() / ".local/bin" / path.name))
    if (
        Path(command).stem.lower() in (kind, kind + "-cli")
        and Path(command).is_absolute()
        and Path(command).is_file()
    ):
        return command
    names = (
        ["opencode-cli.exe", "opencode.exe"] if os.name == "nt" and kind == "opencode" else [kind]
    )
    if kind == "opencode" and os.name != "nt":
        names.append(str(Path.home() / ".opencode/bin/opencode"))
    if os.name != "nt":
        names.extend(
            str(Path.home() / ".local/bin" / name)
            for name in list(names)
            if not Path(name).is_absolute()
        )
    for name in names:
        executable = shutil.which(name)
        if executable and Path(executable).is_absolute():
            return executable


def workspace_root(node, workspace):
    if not workspace:
        return None
    path = Path(workspace).expanduser()
    if not path.is_absolute() or not path.is_dir() or not path.resolve().name:
        raise ValueError("请输入已有工作区目录的绝对路径")
    path = path.resolve()
    if path.is_relative_to(node.home.resolve()):
        raise ValueError("不能使用节点数据目录")
    return str(path)


def bind_project(node, name, directory):
    """Only the local owner may change where incoming project work starts."""
    path, config = editable(node)
    agent = config.agents.get(name)
    if not agent or not agent.runner or agent.runner.kind == "json":
        raise ValueError("请先接入本机原生客户端")
    root = workspace_root(node, directory)
    if root and node.home.resolve().is_relative_to(Path(root)):
        raise ValueError("协作项目不能包含节点数据目录")
    if agent.runner.projectDirectory == root:
        return
    # Changing a member changes the scope of the group's incoming grants.
    group = node.store.collaborations.group(f"{config.nodeId}/{name}")
    pending = node.store.db.execute(
        "SELECT DISTINCT owner FROM tasks WHERE status NOT IN ('completed','expired','canceled')"
    )
    if any(node.store.collaborations.group(row[0]) == group for row in pending):
        raise ValueError("请先处理该项目未结束的协作，再更改目录")
    agent.runner.projectDirectory = root
    save(path, (config.model_dump_json(indent=2) + "\n").encode())
    node.cfg.agents[name].runner.projectDirectory = root
    prune_collaborations(node)
    prune_sessions(node.store.db, node.cfg, node.home)


def connect_client(node, name, kind, workspace=None):
    """Opt in a local MCP-only identity. Never overwrite a configured runner."""
    path, config = editable(node)
    agent = config.agents.get(name)
    if not agent or agent.human or agent.runner:
        raise ValueError("请选择尚未接入客户端的 Agent")
    if kind in agents(config):
        raise ValueError(f"此客户端已由 {agents(config)[kind]} 提供工作区，请使用该 Agent")
    runner = (
        Runner(kind="codex", argv=["codex"])
        if kind == "codex"
        else Runner(kind="acp", adapter=kind)
    )
    executable = native_client(kind, runner)
    if not executable:
        raise ValueError(f"未找到 {kind} 客户端，请先安装并确认 Node 服务能访问它")
    if kind == "codex":
        runner.argv = [executable]
    else:
        runner.executable = executable
    agent.workspace = workspace_root(node, workspace)
    agent.runner = runner
    config = Config.model_validate(config.model_dump())
    save(path, (config.model_dump_json(indent=2) + "\n").encode())
    node.cfg.agents[name] = config.agents[name]
    prune_collaborations(node)
    # Never copy another Agent's workspace into this grant.
    with node.store.db as db:
        db.execute(
            """INSERT OR IGNORE INTO development_sources
               SELECT lower(hex(randomblob(16))),id,?,?,?,?
               FROM devices WHERE admin=1 AND writable=1""",
            (name, kind, executable, agent.workspace),
        )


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
    workspace = workspace_root(node, workspace)
    selected = {}
    for kind, name in agents(node.cfg).items():
        executable = native_client(kind, node.cfg.agents[name].runner)
        if executable:
            selected[kind] = (name, executable, workspace or node.cfg.agents[name].workspace)
    if not selected:
        raise ValueError("未找到可用的本机 Agent 客户端。请检查 Agent 的运行器和客户端路径")
    with db:
        for row in db.execute(
            "SELECT * FROM development_sources WHERE device=?", (device,)
        ).fetchall():
            client = selected.get(row["provider"])
            if not client or client[0] != row["agent"]:
                raise ValueError(
                    f"{row['agent']} 客户端不可用或身份已更换，工作区未更改。"
                    "请恢复客户端，或备份后显式撤销原授权。"
                )
        for kind, (name, executable, root) in selected.items():
            # Keep the source ID, native mapping and both receipt scopes on reconfiguration.
            db.execute(
                """INSERT INTO development_sources VALUES(?,?,?,?,?,?)
                   ON CONFLICT(device,provider) DO UPDATE SET
                   workspace=excluded.workspace, executable=excluded.executable""",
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
    if db.execute("SELECT 1 FROM development_sources WHERE device=? LIMIT 1", (device,)).fetchone():
        return True
    try:
        configure(node, device, True)
    except (OSError, ValueError):
        return False
    return bool(
        db.execute("SELECT 1 FROM development_sources WHERE device=? LIMIT 1", (device,)).fetchone()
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
