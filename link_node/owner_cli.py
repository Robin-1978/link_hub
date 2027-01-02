"""Owner commands through the existing private Node socket."""

import asyncio
import getpass
import json
import ssl
import sys

import qrcode

from . import local

SUBMIT_HELP = """Use the Node owner's OS scheduler for recurring work.
  Only create or change a schedule at the local user's request.
  Use the absolute CLI and HOME paths from the Link MCP hint. HOME is
  the Node data directory. Match the Agent with list_peers.self and check
  its availability with link_node doctor HOME before scheduling.

  link_node submit HOME AGENT --text "Summarize today's news"
  link_node submit HOME AGENT --thread THREAD_ID --text "Follow up"
  link_node sessions HOME AGENT --native
  link_node submit HOME AGENT --session SESSION_ID --text "Continue the review"
  link_node result HOME EVENT_ID

Each submission starts fresh unless you pass a previous threadId or the id
of an idle native session in the bound project. A retry of one occurrence
can reuse its --request-id. Omit it or use a new ID for the next occurrence.
The JSON receipt has eventId and threadId. Check result for completion.
The personal inbox receives the result automatically. Do not send it twice.

For a daily 09:00 job, use local time and name it link-<agent>-<job>,
for example link-codex-morning-news. Run submit as the Node owner.
  Linux    systemd --user timer with OnCalendar=*-*-* 09:00:00
           and a matching oneshot service, or cron 0 9 * * *.
  Windows  Task Scheduler daily trigger at 09:00 with link_node.exe
           as the program and submit HOME AGENT --text ... as arguments.
  macOS    launchd LaunchAgent with StartCalendarInterval Hour 9 Minute 0
           and a separate ProgramArguments entry for each argument.
Check for an existing job first. Update the matching job in place. Before
changing or removing it, verify its command, HOME and Agent. Check the next
run and report the job name. Never put credentials in arguments or logs."""

WORK_COMMANDS = ("submit", "sessions", "result")
COMMANDS = (
    *WORK_COMMANDS,
    "status",
    "connect-client",
    "bind-project",
    "bind-app",
    "apps",
    "revoke-app",
    "join-hub",
    "invite-node",
    "enable-development",
    "disable-development",
)
OPERATIONS = {
    *WORK_COMMANDS,
    "doctor",
    "status",
    "connect-client",
    "bind-project",
    "app-invite",
    "app-status",
    "device-decision",
    "device-revoke",
    "join-hub",
    "invite-node",
    "enable-development",
    "disable-development",
}


async def connect(home):
    path = home / "node.sock"
    if not local.USE_LOOPBACK:
        return await asyncio.open_unix_connection(str(path), limit=1024 * 1024)
    endpoint = json.loads(path.read_bytes())
    name = endpoint["node"]
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_verify_locations(cafile=home / f"{name}.crt")
    return await asyncio.open_connection(
        "127.0.0.1",
        endpoint["port"],
        ssl=ctx,
        server_hostname=name,
        ssl_handshake_timeout=5,
        limit=1024 * 1024,
    )


async def call(home, method, **params):
    try:
        key = (home / "owner.key").read_text().strip()
        reader, writer = await asyncio.wait_for(connect(home), 6)
    except OSError as exc:
        raise ValueError("请先以同一用户启动 link_node serve，无需 --web") from exc
    try:
        packet = {"token": key, "method": method, "params": params}
        writer.write(json.dumps(packet).encode() + b"\n")
        await writer.drain()
        reply = json.loads(await asyncio.wait_for(reader.readline(), 20))
        if "error" in reply:
            raise ValueError(reply["error"])
        return reply["result"]
    finally:
        writer.close()


async def bind(home):
    issue = await call(home, "app-invite")
    ident = issue["id"]
    try:
        data = json.loads(issue["invitation"])
        print(f"{data['node']} · App 管理员 · 5 分钟内用 Link 扫码，请勿分享或录屏")
        print("节点指纹", data["fingerprint"])
        qr = qrcode.QRCode(border=4, error_correction=qrcode.constants.ERROR_CORRECT_L)
        qr.add_data(issue["invitation"])
        qr.print_ascii(tty=sys.stdout.isatty(), invert=True)
        while True:
            state = (await call(home, "app-status"))["pending"]
            if state.get("id") != ident:
                raise ValueError("绑定已取消")
            status = state["status"]
            if status == "confirm":
                print("手机设备指纹", state["fingerprint"])
                answer = await asyncio.to_thread(input, "核对指纹后授权该手机管理整个节点？[y/N] ")
                decision = "approve" if answer.strip().lower() in {"y", "yes"} else "reject"
                await call(home, "device-decision", id=ident, action=decision)
            elif status == "bound":
                print("绑定成功。以后打开 App 即可自动连接。")
                return
            elif status != "waiting":
                raise ValueError(f"绑定未完成 ({status})")
            await asyncio.sleep(0.5)
    finally:
        # Invalidate a displayed QR on Ctrl+C or EOF. Never cancel a newer invitation.
        try:
            await call(home, "device-decision", id=ident, action="cancel")
        except (ValueError, OSError, asyncio.TimeoutError):
            pass


async def run(args, home):
    if args.operation in WORK_COMMANDS:
        if args.operation == "submit":
            text = args.text if args.text is not None else sys.stdin.read(8193)
            params = {
                "agent": args.agent, "text": text, "threadId": args.thread,
                "sessionId": args.session, "ttl": args.ttl,
            }
            if args.request_id is not None:
                params["requestId"] = args.request_id
        elif args.operation == "sessions":
            params = {"agent": args.agent, "native": args.native, "cursor": args.cursor}
        else:
            params = {"eventId": args.event_id}
        print(json.dumps(await call(home, args.operation, **params), ensure_ascii=False))
    elif args.operation == "status":
        info = await call(home, "status")
        if args.expect_version and info["version"] != args.expect_version:
            raise ValueError(f"unexpected Node version {info['version']}")
        print(json.dumps(info, ensure_ascii=False))
    elif args.operation == "bind-project":
        directory = str(args.directory.expanduser().resolve()) if args.directory else None
        await call(home, "bind-project", name=args.agent, directory=directory)
        print("已绑定本机协作项目" if directory else "已解除协作项目绑定")
    elif args.operation == "connect-client":
        result = await call(
            home, "connect-client", name=args.agent, client=args.client,
            workspace=str(args.workspace.expanduser().resolve()) if args.workspace else None,
        )
        print(f"{args.agent} 已接入 {result['client']}")
    elif args.operation in {"enable-development", "disable-development"}:
        workspace = getattr(args, "workspace", None)
        result = await call(
            home,
            args.operation,
            device=args.device,
            workspace=str(workspace.expanduser().resolve()) if workspace else None,
        )
        print(
            "已开放开发项目 " + ", ".join(result["providers"])
            if result["providers"]
            else "已关闭开发项目浏览"
        )
    elif args.operation == "bind-app":
        await bind(home)
    elif args.operation == "apps":
        for row in (await call(home, "app-status"))["bindings"]:
            print(
                row["id"],
                row["owner"],
                "管理员" if row["admin"] else "个人设备",
                "在线" if row["online"] else "离线",
            )
    elif args.operation == "revoke-app":
        await call(home, "device-revoke", id=args.device_id)
        print("设备已撤销")
    elif args.operation == "invite-node":
        print((await call(home, "invite-node"))["link"])
    elif args.operation == "join-hub":
        await call(home, "join-hub", link=getpass.getpass("入网链接（隐藏输入）: "))
        print("已加入 Hub")
