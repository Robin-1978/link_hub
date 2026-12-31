"""Agent-friendly setup and read-only checks, using the same local owner operations."""

import asyncio
import getpass
import json
import shutil
from contextlib import ExitStack
from pathlib import Path

from . import development, owner_cli
from .config import Config, initialize
from .local import node_lock, require_private
from .mcp_config import install
from .version import NODE_VERSION


def register(commands):
    setup = commands.add_parser("setup", help="prepare an Agent and serve locally if not running")
    setup.add_argument("home", type=Path)
    setup.add_argument("node_id")
    setup.add_argument("--client", required=True, choices=("codex", "opencode", "pi", "claude"))
    setup.add_argument("--agent", help="defaults to client name")
    setup.add_argument("--workspace", type=Path, help="initial browsing root for a new client")
    setup.add_argument("--project", type=Path, help="explicit checkout for incoming project work")
    setup.add_argument("--install-mcp", action="store_true", help="configure Codex or OpenCode")
    setup.add_argument(
        "--join", action="store_true", help="prompt privately for an enrollment link"
    )
    setup.add_argument(
        "--bind-app", action="store_true", help="print one private QR and confirm locally"
    )
    commands.add_parser("doctor", help="check service, clients and device readiness").add_argument(
        "home", type=Path
    )


def diagnostics(node):
    """Report presence and usability without exporting paths, tokens or account data."""
    data = node.node_status()
    data["hub"] = "online" if node.membership.online else "offline" if node.cfg.hub else "local"
    data["boundPhones"] = sum(b["admin"] for b in node.devices.state()["bindings"])
    for name, agent in node.cfg.agents.items():
        if agent.human:
            del data["agents"][name]
            continue
        client = development.provider(agent)
        directory = agent.runner and agent.runner.projectDirectory
        data["agents"][name].update(
            client=client,
            installed=bool(client and development.native_client(client, agent.runner)),
            launcher=bool(agent.runner and shutil.which(agent.runner.command()[0])),
            profile=(node.home / f"mcp-{name}.json").is_file(),
            workspace="unset"
            if not agent.workspace
            else "ready"
            if Path(agent.workspace).is_dir()
            else "missing",
            project="isolated"
            if not directory
            else "ready"
            if Path(directory).is_dir() and Path(directory).resolve() == Path(directory)
            else "missing",
        )
    return data


async def doctor(home):
    if not (home / "node.json").exists():
        return {"healthy": False, "next": ["setup"]}
    require_private(home)
    try:
        info = await owner_cli.call(home, "doctor")
    except (ValueError, OSError, asyncio.TimeoutError):
        return {"healthy": False, "next": ["check installed version and start link_node serve"]}
    actions = []
    if info["version"] != NODE_VERSION:
        actions.append("update and restart the local Node")
    for name, item in info["agents"].items():
        if not item["runner"]:
            actions.append(f"{name}: connect-client")
        elif not item["launcher"] or item["state"] == "unavailable":
            actions.append(f"{name}: check runner executable and service PATH")
        if not item["profile"]:
            actions.append(f"{name}: restore local MCP profile")
        if item["project"] == "missing" or item["workspace"] == "missing":
            actions.append(f"{name}: check project and workspace directories")
    if info["hub"] == "local":
        actions.append("join-hub for remote access")
    elif info["hub"] == "offline":
        actions.append("check Hub connectivity")
    elif not info["boundPhones"]:
        actions.append("bind-app")
    return {**info, "next": actions}


async def configure(home, args):
    cfg = Config.model_validate_json((home / "node.json").read_bytes())
    name = args.agent or args.client
    agent = cfg.agents.get(name)
    if cfg.nodeId != args.node_id or not agent or agent.human:
        raise ValueError("节点或 Agent 不匹配，请核对已有配置")
    if agent.runner and development.provider(agent) != args.client:
        raise ValueError("该 Agent 已接入其他客户端")
    if args.join and not cfg.hub:
        link = await asyncio.to_thread(getpass.getpass, "入网链接（隐藏输入）: ")
        await owner_cli.call(home, "join-hub", link=link)
    if not agent.runner:
        await owner_cli.call(
            home,
            "connect-client",
            name=name,
            client=args.client,
            workspace=str(args.workspace.expanduser().resolve()) if args.workspace else None,
        )
    if args.project:
        path = str(args.project.expanduser().resolve(strict=True))
        if agent.runner and agent.runner.projectDirectory not in (None, path):
            raise ValueError("已有不同的协作目录，请在本机使用 bind-project 显式更改")
        await owner_cli.call(home, "bind-project", name=name, directory=path)
    if args.install_mcp:
        install(home, name, args.client)
    info = await doctor(home)
    print(json.dumps(info, ensure_ascii=False), flush=True)
    if args.bind_app and not info.get("boundPhones"):
        await owner_cli.bind(home)


async def setup(home, args, node_class, serve):
    if args.install_mcp and args.client not in ("codex", "opencode"):
        raise ValueError("仅支持自动配合 Codex 或 OpenCode 安装 MCP")
    if not home.exists():
        initialize(home, args.node_id, [args.agent or args.client], human="owner")
    require_private(home)
    with ExitStack() as stack:
        try:
            stack.enter_context(node_lock(home))
        except BlockingIOError:
            await configure(home, args)
            return
        node = node_class(home)
        task = asyncio.create_task(serve(node, 0))
        try:
            for _ in range(100):
                if task.done():
                    await task
                    return
                if (home / "owner.key").exists() and (home / "console.url").exists():
                    break
                await asyncio.sleep(0.05)
            await configure(home, args)
            print("Node 已在前台运行。按 Ctrl+C 退出。", flush=True)
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
