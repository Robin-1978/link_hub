"""Opt-in acceptance test. Use a dedicated Android emulator with an unbound Link APK."""

import asyncio
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest
import test_devices as devices
from websockets.asyncio.server import serve

from examples.demo import call, client
from link_hub.__main__ import Relay
from link_node.config import Config, Direct, Hub, initialize

SERIAL = os.getenv("LINK_ANDROID_SERIAL")
CAMERA = os.getenv("LINK_ANDROID_CAMERA_IMAGE")
PACKAGE = "dev.linkhub.link_app"


async def adb(*args, stdin=None):
    result = await asyncio.to_thread(
        subprocess.run,
        ["adb", "-s", SERIAL, *args],
        input=stdin,
        text=True,
        capture_output=True,
        check=True,
        timeout=45,
    )
    return result.stdout


async def visible(label="", *, pin=None, field=False, button=False):
    # Do not persist UI dumps or output the enrollment text, even on failure.
    for _ in range(6):
        try:
            xml = await adb("shell", "-tt", "uiautomator dump /dev/tty")
        except subprocess.CalledProcessError:
            # Android can tear down the accessibility root during activity transitions.
            await asyncio.sleep(0.3)
            continue
        if "<hierarchy" not in xml or "</hierarchy>" not in xml:
            continue
        tree = ElementTree.fromstring(xml[xml.index("<hierarchy") : xml.index("</hierarchy>") + 12])
        for el in tree.iter("node"):
            text = el.get("text") or el.get("content-desc", "")
            if field:
                matches = el.get("class") == "android.widget.EditText"
            elif pin:
                matches = pin.replace(":", "") == re.sub(r"[\s:]", "", text)
            elif button:
                matches = (
                    text.partition("\n")[0] == label
                    and el.get("class") == "android.widget.Button"
                    and el.get("clickable") == "true"
                )
            else:
                matches = label in text
            if matches:
                return el
    pytest.fail(f"Android control not found: {label or ('fingerprint' if pin else 'text field')}")


async def tap(label="", *, field=False, button=False):
    el = await visible(label, field=field, button=button)
    x, y, right, bottom = map(int, re.findall(r"\d+", el.get("bounds")))
    await adb("shell", "input", "tap", str((x + right) // 2), str((y + bottom) // 2))


async def type_text(text):
    await tap(field=True)
    await asyncio.sleep(0.6)
    # Pass the one-time ticket over stdin so it cannot appear in host process arguments.
    await adb("shell", "-T", stdin=f"input text {shlex.quote(text)}\n")
    if "mInputShown=true" in await adb("shell", "dumpsys", "input_method"):
        await adb("shell", "input", "keyevent", "BACK")
    await asyncio.sleep(0.5)


async def launch():
    await adb("shell", "am", "start", "-W", "-n", f"{PACKAGE}/.MainActivity")


def camera_image(matrix):
    """Feed the same matrix as the Node console to the emulator's imagefile camera."""
    import png

    size = len(matrix)
    with Path(CAMERA).open("wb") as output:
        png.Writer(640, 480, greyscale=True).write(
            output,
            (
                [
                    0
                    if 54 <= x < 306
                    and 114 <= y < 366
                    and matrix[(y - 114) * size // 252][(x - 54) * size // 252]
                    else 255
                    for x in range(640)
                ]
                for y in range(480)
            ),
        )


@pytest.mark.skipif(
    not SERIAL or not CAMERA, reason="requires dedicated emulator with imagefile camera"
)
async def test_agent_to_android_and_back(tmp_path, monkeypatch):
    assert re.fullmatch(r"emulator-\d+", SERIAL)
    assert (await adb("shell", "getprop", "ro.kernel.qemu")).strip() == "1"
    p2p = os.getenv("LINK_ANDROID_P2P") == "1"
    chat = os.getenv("LINK_ANDROID_CHAT") == "1"
    if p2p:
        from link_node import direct

        connections = []

        class ObservedPipe(direct.Pipe):
            def __init__(self, stun):
                super().__init__(stun)
                connections.append(self.pc)

        monkeypatch.setattr(direct, "Pipe", ObservedPipe)
    await launch()
    await tap("绑定第一个节点")
    token = secrets.token_urlsafe(32)
    relay = Relay({"east": token}, [])
    async with serve(relay.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        hub = Hub(url=f"ws://127.0.0.1:{port}/link", token=token)
        initialize(tmp_path / "east", "east", ["bot"], human="owner", hub=hub)
        # Loopback enables host ICE. Set the intended path before starting this test Node.
        config = tmp_path / "east" / "node.json"
        cfg = Config.model_validate_json(config.read_bytes())
        cfg.direct = Direct(devices=p2p)
        config.write_text(cfg.model_dump_json())
        if chat:
            devices.enable_chat_runner(tmp_path / "east")
        await adb("reverse", "--no-rebind", f"tcp:{port}", f"tcp:{port}")
        try:
            async with devices.running((relay, tmp_path)) as (node, owner):
                await devices.post(owner, "local", name="owner", other="bot")
                if chat:
                    assert node.cfg.agents["bot"].chatFrom == ["east/owner"]
                invite = await devices.post(owner, "app-invite")
                await adb("shell", "pm", "grant", PACKAGE, "android.permission.CAMERA")
                camera_image(invite["qr"])
                try:
                    await tap("扫描二维码")
                    await visible(pin=json.loads(invite["invitation"])["fingerprint"])
                    await visible("完整 Node 管理")
                finally:
                    camera_image([[False]])
                await tap("指纹一致，申请绑定")
                await devices.wait(lambda: node.devices.pending.get("status") == "confirm", 30)
                await visible(pin=node.devices.pending["fingerprint"])
                await devices.post(owner, "device-decision", id=invite["id"], action="approve")
                await devices.wait(lambda: node.devices.online, 20)
                await visible("Link 收件箱")
                if p2p:
                    await devices.wait(lambda: node.devices.direct, 25)
                    await connections[-1].close()
                    await devices.wait(lambda: not node.devices.direct)
                await tap("节点\n")
                if p2p:
                    await visible("Hub 中继")
                await tap("管理节点")
                await tap("添加 Agent")
                await type_text("reviewer")
                await tap("保存")
                await devices.wait(lambda: "reviewer" in node.cfg.agents)
                assert not node.cfg.agents["reviewer"].human
                await adb("shell", "input", "keyevent", "BACK")
                if p2p:
                    await devices.wait(lambda: node.devices.direct, 45)
                    await visible("P2P 直连")
                    (socket,) = [ws for ws, joined in relay.devices.values() if joined.done()]
                    await socket.close()
                    await devices.wait(lambda: not relay.devices)
                await tap("工作台")
                async with client(tmp_path, "east") as agent:
                    question = await call(
                        agent, "send", to="east/owner", text="Check logs?"
                    )
                    await tap("Link 收件箱")
                    await tap("Check logs?")
                    await type_text("read-only")
                    await tap("发送", button=True)
                    await devices.wait(lambda: node.store.read("east/bot")["events"], 10)
                    (reply,) = (await call(agent, "read_inbox"))["events"]
                    assert reply["text"] == "read-only" and reply["sender"] == "east/owner"
                    assert reply["replyTo"] == question["eventId"]
                    assert reply["threadId"] == question["threadId"]
                    answer = await call(agent, "wait_reply", eventId=question["eventId"], timeout=0)
                    assert answer["state"] == "replied"
                    assert answer["reply"]["eventId"] == reply["eventId"]
                    await tap("切换会话")
                    await tap("新建会话")
                    await type_text("Second")
                    await tap("发送", button=True)
                    await devices.wait(lambda: len(node.store.read("east/bot")["events"]) == 2, 10)
                    threads = await call(agent, "list_threads", peer="east/owner")
                    second, first = threads["threads"]
                    assert second["threadId"] != first["threadId"] == question["threadId"]
                    assert second["title"] == "Second" and first["count"] == 2
                    await tap("切换会话")
                    await tap("Check logs?")
                    await visible("read-only")
                    assert "mInputShown=true" not in await adb("shell", "dumpsys", "input_method")
                    if chat:
                        await tap("新会话", button=True)
                        await type_text("Third")
                        await tap("发送", button=True)

                        def turns():
                            # Progress events such as "started" are not conversation turns.
                            return [
                                event
                                for event in node.store.recent("east/owner", "east/bot")
                                if event["kind"] == "message"
                            ]

                        await devices.wait(lambda: len(turns()) == 6, 10)
                        fresh, result = turns()[-2:]
                        assert fresh["threadId"] not in (first["threadId"], second["threadId"])
                        assert result["replyTo"] == fresh["eventId"] and result["text"] == "1"
                        await visible("Third")
                        await tap("切换会话")
                        await tap("Second")
                        await type_text("Continue")
                        await tap("发送", button=True)
                        await devices.wait(lambda: len(turns()) == 8, 10)
                        latest = turns()[-1]
                        assert latest["threadId"] == second["threadId"] and latest["text"] == "2"
                        assert not node.store.db.execute("SELECT 1 FROM tasks").fetchone()
                    if p2p:
                        assert node.devices.direct and not relay.devices
                    else:
                        assert not node.devices.direct and relay.devices
                    await adb("shell", "am", "force-stop", PACKAGE)
                    await devices.wait(lambda: not node.devices.online, 50 if p2p else 10)
                    await call(
                        agent,
                        "send",
                        to="east/owner",
                        text="While stopped",
                        newThread=True,
                    )
                if upgrade := os.getenv("LINK_ANDROID_UPGRADE_APK"):
                    await adb("install", "-r", upgrade)
                await launch()
                await tap("Link 收件箱")
                await visible("While stopped")
                await adb("shell", "input", "keyevent", "BACK")
                (binding,) = node.devices.online
                if os.getenv("LINK_ANDROID_ALERTS") == "1":
                    await check_background_alerts(node, binding, tmp_path, monkeypatch)
                await devices.post(owner, "device-revoke", id=binding)
                await devices.wait(lambda: not node.devices.online, 10)
                await tap("节点\n")
                await visible("离线")
                await tap("节点详情与证书")
                await tap("移除本机绑定")
                await tap("移除绑定")
                await visible("绑定第一个节点")
        finally:
            await adb("reverse", "--remove", f"tcp:{port}")


async def check_background_alerts(node, binding, root, monkeypatch):
    from test_projects import browse, device
    from test_submissions import cli

    from link_node import development, projects
    from link_node._protocol import DevelopmentSend
    from link_node.config import Runner
    from link_node.project_adapters import ACPProject

    async def has_notification(text):
        for _ in range(15):
            if text in await adb("shell", "dumpsys", "notification", "--noredact"):
                return
            await asyncio.sleep(1)
        pytest.fail("Expected background work alert")

    async def open_notification(text):
        await adb("shell", "cmd", "statusbar", "expand-notifications")
        await asyncio.sleep(1)
        await tap(text)
        await visible("TestProject")

    project = root / "TestProject"
    project.mkdir()
    monkeypatch.setattr(ACPProject, "_command", lambda _: [sys.executable, "-c", devices.ACP_FIXTURE])
    monkeypatch.setattr(development, "native_client", lambda *_: sys.executable)
    node.cfg.agents["reviewer"].runner = Runner(kind="acp", adapter="pi")
    development.configure(node, binding, True, str(project))
    phone = device(node, binding)
    src = next(s["id"] for s in phone.version()[1]["admin"]["developmentSources"] if s["provider"] == "pi")
    repo = (await phone.dispatch(browse(src)))["items"][0]["id"]
    await tap("节点\n")
    await tap("后台工作通知")
    await tap("ALLOW")
    await asyncio.sleep(1)
    status = await adb("shell", "dumpsys", "activity", "services", PACKAGE)
    assert "LinkMessages" in status and "isForeground=true" in status
    await adb("shell", "input", "keyevent", "HOME")
    await adb("shell", "input", "keyevent", "SLEEP")
    try:
        await asyncio.sleep(1)
        selection = browse(src, "create", project=repo, text="confirm", clientRequestId="one")
        share = (await phone.dispatch(selection))["share"]
        await has_notification("工作会话需要确认")
    finally:
        await adb("shell", "input", "keyevent", "WAKEUP")
        await adb("shell", "wm", "dismiss-keyguard")
    await asyncio.sleep(1)
    await open_notification("工作会话需要确认")
    await visible("Read project")
    await tap("查看", button=True)
    await tap("仅允许一次")
    await visible("small/low")
    await adb("shell", "input", "keyevent", "HOME")
    await asyncio.sleep(1)
    send = DevelopmentSend(share=share, text="hold", clientRequestId="two")
    assert (await projects.dispatch(node, binding, send))["state"] == "accepted"
    await devices.wait(lambda: share not in node.requests.jobs, 15)
    await has_notification("本轮工作已结束")
    await open_notification("本轮工作已结束")
    await visible("hold")
    await tap("回到工作台")
    await adb("shell", "input", "keyevent", "HOME")
    await asyncio.sleep(1)
    async with client(root, "east") as agent:
        await call(
            agent, "send", to="east/owner", text="Evening walk",
            responsePolicy="none", newThread=True,
        )
    await has_notification("收到 Agent 提醒")
    assert "Evening walk" not in await adb("shell", "dumpsys", "notification", "--noredact")
    await adb("shell", "cmd", "statusbar", "expand-notifications")
    await asyncio.sleep(1)
    await tap("收到 Agent 提醒")
    await visible("Evening walk")
    await adb("shell", "input", "keyevent", "BACK")
    if "bot" in node.workers:
        await adb("shell", "input", "keyevent", "HOME")
        await asyncio.sleep(1)
        submitted = await cli(
            node.home, "send", to="bot", text="Inspect CI run", work={}, clientRequestId="android-ci"
        )
        await has_notification("协作已返回结果")
        status = await cli(node.home, "wait_reply", eventId=submitted["eventId"], timeout=0)
        assert status["state"] == "completed"
        await adb("shell", "cmd", "statusbar", "expand-notifications")
        await asyncio.sleep(1)
        await tap("协作已返回结果")
        await visible("Inspect CI run")
        await adb("shell", "input", "keyevent", "BACK")
    await tap("节点\n")
    await tap("后台工作通知")
    await asyncio.sleep(1)
    assert "LinkMessages" not in await adb("shell", "dumpsys", "activity", "services", PACKAGE)
    await tap("工作台")
