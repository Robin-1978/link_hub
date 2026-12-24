"""Headless enrollment through the existing private Node socket, never an HTTP listener."""

import asyncio
import getpass
import json
import shutil
import ssl
import sys
from pathlib import Path

import qrcode

from . import local

COMMANDS = (
    "bind-app",
    "apps",
    "revoke-app",
    "join-hub",
    "invite-node",
    "share-session",
    "shared-sessions",
    "unshare-session",
)
OPERATIONS = {
    "app-invite",
    "app-status",
    "device-decision",
    "device-revoke",
    "join-hub",
    "invite-node",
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
                answer = input("核对指纹后授权该手机管理整个节点？[y/N] ")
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
    if args.operation == "share-session":
        executable = shutil.which(args.executable or args.provider)
        if not executable:
            raise ValueError("未找到本机客户端，请指定 --executable")
        project = args.project.resolve()
        result = await call(
            home,
            args.operation,
            provider=args.provider,
            native=args.session,
            directory=str(project),
            executable=str(Path(executable).absolute()),
            title=args.title or project.name,
            device=args.device,
        )
        print("已分享", result["id"])
    elif args.operation == "unshare-session":
        await call(home, args.operation, share=args.share)
        print("已取消分享")
    elif args.operation == "shared-sessions":
        for item in (await call(home, args.operation))["shares"]:
            print(item["id"], item["device"], item["provider"], item["title"])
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
