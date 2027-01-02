"""Local authenticated control socket and process lifecycle."""

import argparse
import asyncio
import base64
import getpass
import hmac
import json
import logging
import os
import secrets
import shutil
import signal
import sqlite3
import tempfile
from contextlib import ExitStack, suppress
from pathlib import Path

from pydantic import ValidationError

from . import _protocol as rpc
from . import onboarding, owner_cli
from .adapters import ADAPTER_REGISTRY, adapter_command
from .capabilities import system_snapshot
from .config import Config, Hub, Runner, initialize
from .contacts import ensure_owner_contacts
from .devices import Devices
from .events import work_options
from .local import console_ready, local_server, node_lock, require_private, save
from .management import Management
from .mcp_config import install as install_mcp
from .membership import Membership
from .project_requests import Requests
from .runners import invoke, worker
from .store import Store
from .transport import link
from .version import NODE_VERSION


class Node:
    def __init__(self, home: Path):
        self.home = home
        self.cfg = Config.model_validate_json((home / "node.json").read_bytes())
        # Older nodes could create an Agent and a human owner independently,
        # leaving the internal local route absent. Repair that one-way setup
        # before opening the store or accepting MCP calls.
        ensure_owner_contacts(self)
        self.online = set()
        self.paths = {}
        self.store = Store(home / "node.sqlite", self.cfg)
        self.running = {}
        self.workers = {}
        self.turns = {}
        self.links = {}
        self.peer_calls = {}
        self.management = Management(self)
        self.membership = Membership(self)
        self.devices = Devices(self)
        self.requests = Requests(self)
        self.owner_key = secrets.token_urlsafe(32)

    def system_resources(self):
        """Return the bounded, read-only host snapshot used by Link MCP."""
        return system_snapshot(self.home)

    def _agent_name(self, token):
        if not isinstance(token, str) or not token.isascii():
            raise ValueError("invalid request")
        for name, agent in self.cfg.agents.items():
            if not agent.human and hmac.compare_digest(token, agent.token):
                return name
        raise ValueError("unauthorized")

    def call(self, token, method, params):
        if not isinstance(token, str) or not isinstance(params, dict):
            raise TypeError("invalid request")
        if token in self.turns:
            return self.turns[token].call(method, params)
        return self.operate(self._agent_name(token), method, params)

    async def call_async(self, token, method, params):
        if method == "wait_reply":
            return await self.wait_reply(token, **params)
        if method == "download_attachment":
            if token in self.turns:
                return await self.turns[token].download_attachment(params)
            name = self._agent_name(token)
            return await self.read_attachment(f"{self.cfg.nodeId}/{name}", **params)
        if method == "peer_status" and token not in self.turns:
            return await self.peer_status(self._agent_name(token), params)
        return self.call(token, method, params)

    async def wait_reply(self, token, eventId, timeout=30):
        """Wait locally. Recheck the identity and any turn grant on every wake."""
        if type(timeout) is not int or not 0 <= timeout <= 60:
            raise ValueError("timeout must be between 0 and 60 seconds")
        if not isinstance(eventId, str) or not 1 <= len(eventId) <= 96:
            raise ValueError("invalid eventId")
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while True:
            status = self.call(token, "wait_reply", {"eventId": eventId})
            if status["state"] not in {"queued", "delivered", "waiting_approval", "ready", "running"}:
                return status | {"timedOut": False}
            remaining = end - loop.time()
            if remaining <= 0:
                return status | {"timedOut": True}
            # No await between the snapshot and capturing the signal. Rotate
            # rather than clear it: concurrent waiters must all see the change.
            if self.store.changed.is_set():
                self.store.changed = asyncio.Event()
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self.store.changed.wait(), remaining)

    def node_status(self, agent=None):
        active = {
            row["owner"].split("/", 1)[1]
            for row in self.store.db.execute(
                "SELECT owner FROM events WHERE chat='running'"
            ).fetchall()
        }
        active.update(
            row["owner"].split("/", 1)[1]
            for row in self.store.db.execute(
                "SELECT owner FROM tasks WHERE status='running'"
            ).fetchall()
        )
        names = [agent] if agent else list(self.cfg.agents)
        if any(name not in self.cfg.agents for name in names):
            raise ValueError("unknown agent")
        return {
            "nodeId": self.cfg.nodeId,
            "version": NODE_VERSION,
            "healthy": True,
            "agents": {
                name: {
                    "runner": self.cfg.agents[name].runner.kind
                    if self.cfg.agents[name].runner
                    else None,
                    "state": "running"
                    if name in active
                    else "unavailable"
                    if self.cfg.agents[name].runner and name not in self.workers
                    else "idle",
                }
                for name in names
            },
        }

    async def handle_peer_rpc(self, peer, method, params):
        if method != rpc.NODE_STATUS or not isinstance(params, dict):
            raise ValueError("unsupported peer control method")
        return self.node_status(params.get("agent"))

    async def peer_status(self, name, params):
        if not isinstance(params, dict) or not params.get("peer") or not isinstance(params["peer"], str):
            raise ValueError("peer is required")
        address = params["peer"]
        if address not in self.cfg.agents[name].contacts:
            raise ValueError("unknown contact")
        remote, target = address.split("/", 1)
        if remote == self.cfg.nodeId:
            return self.node_status(target)
        client = self.peer_calls.get(remote)
        if client is None:
            raise ValueError("peer offline")
        try:
            return await client.call(rpc.NODE_STATUS, {"agent": target})
        except (ConnectionError, ValueError) as exc:
            raise ValueError("peer status unavailable") from exc

    async def read_attachment(self, owner, id, offset=0, limit=49152):
        row = self.store.attachments.row(owner, id)
        if row["state"] == "ready":
            result = self.store.attachments.read_local(owner, id, offset, limit)
        elif row["state"] == "remote":
            remote = row["sender"].split("/", 1)[0]
            client = self.peer_calls.get(remote)
            if client is None:
                raise ValueError("sender node is offline")
            result = await client.call(
                "attachment.read", {"id": id, "offset": offset, "limit": limit}
            )
            if result.get("attachment") != self.store.attachments._json(row):
                raise ValueError("attachment metadata changed")
            result = dict(result)
            result["data"] = base64.b64decode(result["data"], validate=True)
        else:
            raise ValueError("attachment is not complete")
        result = dict(result)
        result["data"] = base64.b64encode(result["data"]).decode("ascii")
        return result

    def operate(self, name, method, params):
        cfg = self.cfg
        agent = cfg.agents[name]
        owner = f"{cfg.nodeId}/{name}"
        store = self.store
        if {"parent", "origin", "deadline"} & params.keys():
            raise ValueError("node-owned fields")
        if method == "list_peers":
            return {
                "self": owner,
                "peers": [
                    {
                        "address": p,
                        "connected": p.split("/")[0] in self.online | {cfg.nodeId},
                        "path": "local"
                        if p.split("/")[0] == cfg.nodeId
                        else self.paths.get(p.split("/")[0], "offline"),
                        "allowedIncomingTasks": allowed,
                    }
                    for p, allowed in agent.contacts.items()
                ],
                "rooms": [room for room, roster in cfg.rooms.items() if owner in roster],
            }
        if method == "list_threads":
            return store.threads(owner, **params)
        if method == "send":
            to = params.get("to")
            if isinstance(to, str) and not to.startswith("#") and to not in agent.contacts:
                raise ValueError(
                    f"Unknown contact for {owner}. Use list_peers or add the contact "
                    "under this Agent in the Node console or App."
                )
            params = dict(params)
            capability, ttl = work_options(
                params.pop("work", None), params.get("responsePolicy", "required")
            )
            return store.send(
                owner,
                kind="request_task" if capability else "message",
                capability=capability,
                ttl=ttl,
                **params,
            )
        if method == "upload_attachment":
            params = dict(params)
            data = params.pop("data", None)
            if not isinstance(data, str):
                raise ValueError("attachment data is required")
            try:
                raw = base64.b64decode(data, validate=True)
            except (ValueError, TypeError):
                raise ValueError("invalid attachment data") from None
            offset = params.pop("offset", 0)
            complete = params.pop("complete", False)
            return store.attachments.stage(owner, params, offset, raw, complete)
        if method == "read_inbox":
            return store.inbox(owner, **params)
        if method == "wait_reply":
            return store.reply_status(owner, **params)
        raise ValueError("unknown operation or missing argument")

    async def serve_client(self, reader, writer):
        try:
            try:
                line = await asyncio.wait_for(reader.readline(), 10)
                req = json.loads(line)
                if hmac.compare_digest(self.owner_key, req["token"]):
                    if req["method"] not in owner_cli.OPERATIONS:
                        raise ValueError("unknown local operation")
                    else:
                        value = await self.management.local_action(
                            req["method"], json.dumps(req["params"]).encode()
                        )
                else:
                    value = await self.call_async(req["token"], req["method"], req["params"])
                response = {"result": value}
            except ValidationError:
                response = {"error": "invalid input or policy"}
            except (TypeError, KeyError, asyncio.TimeoutError):
                response = {"error": "invalid parameters"}
            except ValueError as exc:
                response = {"error": str(exc)}
            writer.write(json.dumps(response, ensure_ascii=False).encode() + b"\n")
            await writer.drain()
        except ConnectionError:
            # The caller may close while a turn is being suspended or canceled.
            pass
        finally:
            writer.close()

    def sync_links(self):
        peers = self.cfg.peers
        for peer, task in list(self.links.items()):
            if task.done():
                del self.links[peer]
                if not task.cancelled():
                    task.result()
            elif peer not in peers:
                task.cancel()
        for peer in peers - self.links.keys():
            self.links[peer] = asyncio.create_task(
                link(
                    self.store,
                    self.home,
                    peer,
                    self.online,
                    self.paths,
                    self.peer_calls,
                    self.handle_peer_rpc,
                )
            )

    def start_worker(self, name):
        runner = self.cfg.agents[name].runner
        if runner and name not in self.workers:
            self.workers[name] = asyncio.create_task(worker(self, name, runner))

    async def run(self, web_port=None):
        jobs = []
        try:
            (self.home / "console.url").unlink(missing_ok=True)
            async with local_server(self.home, self.cfg.nodeId, self.serve_client) as server:
                save(self.home / "owner.key", self.owner_key.encode())
                jobs.append(asyncio.create_task(self.maintain()))
                jobs.append(asyncio.create_task(self.membership.run()))
                self.devices.start()
                jobs.append(asyncio.create_task(self.requests.run()))
                if web_port is not None:
                    from .console import Console

                    jobs.append(asyncio.create_task(Console(self).run(web_port)))
                for name in self.cfg.agents:
                    self.start_worker(name)
                await asyncio.gather(server.serve_forever(), *jobs)
        finally:
            (self.home / "owner.key").unlink(missing_ok=True)
            await self.management.pairing.close()
            jobs.extend(self.links.values())
            jobs.extend(self.workers.values())
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            await self.devices.close()
            self.store.db.close()

    async def maintain(self):
        while True:
            for name, job in list(self.workers.items()):
                if not job.done():
                    continue
                error = None if job.cancelled() else job.exception()
                if isinstance(error, sqlite3.Error):
                    raise error  # The database is shared by every identity.
                del self.workers[name]
                logging.getLogger(__name__).error(
                    "Agent worker %s stopped (%s)", name, type(error).__name__
                )
                self.store.interrupt_work(f"{self.cfg.nodeId}/{name}")
            self.sync_links()
            await asyncio.sleep(1)
            self.store.expire()


async def serve(node, web_port=None):
    loop = asyncio.get_running_loop()
    task = asyncio.create_task(node.run(web_port))
    installed = False
    try:
        # asyncio.run handles Ctrl+C on Windows, whose loop has no signal API.
        if os.name != "nt":
            with suppress(NotImplementedError):
                loop.add_signal_handler(signal.SIGTERM, task.cancel)
                installed = True
        await task
    except asyncio.CancelledError:
        pass
    finally:
        if installed:
            loop.remove_signal_handler(signal.SIGTERM)


async def probe_acp(argv):
    executable = shutil.which(argv[0])
    if not executable:
        raise ValueError(f"command not found: {argv[0]}")
    command = [str(Path(executable).absolute()), *argv[1:]]
    runner = Runner(kind="acp", argv=command, auto=["probe"])
    with tempfile.TemporaryDirectory() as tmp:
        result = await asyncio.wait_for(invoke(runner, Path(tmp), None), 15)
    return result | {"kind": "acp", "argv": command}


async def bootstrap_node(home, node_id, agents, human, join_link=None):
    """Create a new Node and optionally redeem one Hub invite in one run.

    The invite is consumed only after the local identity and certificate have
    been written. A failed enrollment leaves a valid local-only Node so the
    owner can retry ``join-hub`` without regenerating its identity.
    """
    initialize(home, node_id, agents, human=human)
    if not join_link:
        return
    node = Node(home)
    try:
        await node.membership.join(join_link)
    finally:
        await node.management.pairing.close()
        node.store.db.close()


def main():
    parser = argparse.ArgumentParser(description="Local Link Hub node")
    commands = parser.add_subparsers(required=True, dest="operation")
    onboarding.register(commands)
    probe = commands.add_parser("probe-acp", help="check ACP initialization without a prompt")
    probe.add_argument("client", choices=ADAPTER_REGISTRY)
    probe.add_argument("--executable", help="override the local adapter executable")
    init = commands.add_parser("init", help="create a private directory and a new node certificate")
    init.add_argument("home", type=Path)
    init.add_argument("node_id")
    init.add_argument("agents", nargs="*")
    init.add_argument("--human", help="create an independent local console identity")
    init.add_argument("--hub", help="WebSocket URL ending in /link (prompt for the node token)")
    init.add_argument("--ca", help="path to private CA for the hub")
    bootstrap = commands.add_parser(
        "bootstrap",
        help="create a Node with a local owner and optionally join Hub with one invite",
    )
    bootstrap.add_argument("home", type=Path)
    bootstrap.add_argument("node_id")
    bootstrap.add_argument("agents", nargs="*")
    bootstrap.add_argument("--human", default="owner", help="local owner identity")
    bootstrap.add_argument(
        "--join",
        help="one-time wss://.../link#join=... invite; omitted keeps the Node local",
    )
    start = commands.add_parser("serve")
    start.add_argument("home", type=Path)
    start.add_argument(
        "--web",
        type=int,
        nargs="?",
        const=8787,
        metavar="PORT",
        help="serve the local console on 127.0.0.1 (default 8787, 0 for auto)",
    )
    commands.add_parser("console", help="show the private owner URL").add_argument(
        "home", type=Path
    )
    for name in owner_cli.COMMANDS:
        command = commands.add_parser(name)
        command.add_argument("home", type=Path)
        if name == "status":
            command.add_argument("--expect-version")
        elif name == "submit":
            command.description = "Queue local Agent work and return a JSON receipt."
            command.formatter_class = argparse.RawDescriptionHelpFormatter
            command.epilog = owner_cli.SUBMIT_HELP
            command.add_argument("agent")
            command.add_argument("--text", help="work instructions (default reads stdin)")
            command.add_argument("--request-id", help="stable id for retries of the same job")
            command.add_argument("--ttl", type=int, default=3600, help="deadline in seconds")
            choice = command.add_mutually_exclusive_group()
            choice.add_argument("--thread", help="continue a previous submission thread")
            choice.add_argument("--session", help="continue a session from sessions --native")
        elif name == "sessions":
            command.add_argument("agent")
            command.add_argument("--native", action="store_true", help="list bound IDE sessions")
            command.add_argument("--cursor", type=int, help="next cursor returned by sessions")
        elif name == "result":
            command.add_argument("event_id")
        elif name == "bind-project":
            command.add_argument("agent")
            choice = command.add_mutually_exclusive_group(required=True)
            choice.add_argument("--directory", type=Path)
            choice.add_argument("--clear", action="store_true")
        elif name == "connect-client":
            command.add_argument("agent")
            command.add_argument("client", choices=("codex", "opencode", "claude", "pi"))
            command.add_argument("--workspace", type=Path, help="initial mobile workspace directory")
        elif name == "revoke-app":
            command.add_argument("device_id")
        elif name in {"enable-development", "disable-development"}:
            command.add_argument("--device")
            if name == "enable-development":
                command.add_argument(
                    "--workspace",
                    type=Path,
                    help="also allow opening and creating folders under this directory",
                )
    recover = commands.add_parser("recover", help="release a reviewed blocked task while offline")
    recover.add_argument("home", type=Path)
    recover.add_argument("agent")
    recover.add_argument("task_id")
    recover.add_argument("version", type=int)
    mcp = commands.add_parser(
        "install-mcp",
        help="install the selected Node Agent Link MCP into native user configuration",
    )
    mcp.add_argument("home", type=Path)
    mcp.add_argument("agent")
    mcp.add_argument("--client", choices=("codex", "opencode", "all"), default="all")
    mcp.add_argument("--config", type=Path, help="optional existing client config to migrate")
    args = parser.parse_args()
    if args.operation == "probe-acp":
        command = adapter_command(args.client, args.executable)
        try:
            print(json.dumps(asyncio.run(probe_acp(command)), indent=2))
        except (OSError, ValueError, TypeError, KeyError, asyncio.TimeoutError) as exc:
            parser.error(f"ACP initialization failed ({type(exc).__name__}): {exc}")
        return
    home = args.home.resolve()
    if os.name != "nt":
        os.umask(0o077)
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("aioice").setLevel(logging.WARNING)
    if args.operation in ("setup", "doctor"):
        try:
            if args.operation == "doctor":
                print(json.dumps(asyncio.run(onboarding.doctor(home)), ensure_ascii=False))
            else:
                asyncio.run(onboarding.setup(home, args, Node, serve))
        except (OSError, ValueError, TypeError, EOFError, asyncio.TimeoutError) as exc:
            parser.error(str(exc))
        except KeyboardInterrupt:
            pass
        return
    if args.operation == "init":
        if not (args.agents or args.human) or (args.ca and not args.hub):
            parser.error("specify an agent or --human, and use --ca only with --hub")
        hub = None
        if args.hub:
            hub = Hub(url=args.hub, token=getpass.getpass("Hub token: "), ca=args.ca)
        initialize(home, args.node_id, args.agents, human=args.human, hub=hub)
        return
    if args.operation == "bootstrap":
        try:
            asyncio.run(
                bootstrap_node(
                    home,
                    args.node_id,
                    args.agents,
                    args.human,
                    args.join,
                )
            )
            print(f"Link Node 已初始化：{home}")
            if args.agents:
                print("启动服务后，在本机网页选中 Agent，点击「接入客户端」以启用手机工作区。")
            if args.join:
                print("已加入 Hub。请启动 serve，再用本机控制台绑定 App。")
            else:
                print("当前为本地模式。需要入网时再执行 join-hub。")
        except (OSError, ValueError, TypeError, asyncio.TimeoutError) as exc:
            parser.error(str(exc))
        return
    try:
        require_private(home)
    except OSError as exc:
        parser.error(str(exc))
    if args.operation in owner_cli.COMMANDS:
        try:
            asyncio.run(owner_cli.run(args, home))
        except (OSError, ValueError, EOFError, asyncio.TimeoutError) as exc:
            parser.error(str(exc))
        except KeyboardInterrupt:
            pass
        return
    if args.operation == "console":
        if not console_ready(home):
            parser.error("start the node with serve --web first")
        print((home / "console.url").read_text(encoding="utf-8").strip())
        return
    if args.operation == "install-mcp":
        try:
            require_private(home)
            for path, status in install_mcp(home, args.agent, args.client, args.config):
                print(f"Link MCP {status}: {path}")
        except (OSError, ValueError, TypeError) as exc:
            parser.error(str(exc))
        return
    with ExitStack() as stack:
        try:
            stack.enter_context(node_lock(home))
        except BlockingIOError:
            parser.error("node is already running")
        node = Node(home)
        if args.operation == "recover":
            try:
                owner = f"{node.cfg.nodeId}/{args.agent}"
                print(json.dumps(node.store.recover(owner, args.task_id, args.version)))
            except ValueError as exc:
                parser.error(str(exc))
            finally:
                node.store.db.close()
            return
        try:
            asyncio.run(serve(node, args.web))
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
