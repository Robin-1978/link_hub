"""Opt-in acceptance test. Use a dedicated Android emulator with an unbound Link APK."""

import asyncio
import json
import os
import re
import secrets
import shlex
import subprocess
from xml.etree import ElementTree

import pytest
from websockets.asyncio.server import serve

import test_devices as devices
from examples.demo import call, client
from link_hub.__main__ import Relay
from link_node.config import Hub, initialize

SERIAL = os.getenv("LINK_ANDROID_SERIAL")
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


async def visible(label="", *, pin=None, field=False):
    # Do not persist UI dumps or output the enrollment text, even on failure.
    for _ in range(6):
        xml = await adb("shell", "-tt", "uiautomator dump /dev/tty")
        if "<hierarchy" not in xml or "</hierarchy>" not in xml:
            continue
        tree = ElementTree.fromstring(xml[xml.index("<hierarchy") : xml.index("</hierarchy>") + 12])
        for el in tree.iter("node"):
            text = el.get("text") or el.get("content-desc", "")
            if field:
                matches = el.get("class") == "android.widget.EditText"
            elif pin:
                matches = pin.replace(":", "") == re.sub(r"[\s:]", "", text)
            else:
                matches = label in text
            if matches:
                return el
    pytest.fail(f"Android control not found: {label or ('fingerprint' if pin else 'text field')}")


async def tap(label="", *, field=False):
    el = await visible(label, field=field)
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


@pytest.mark.skipif(not SERIAL, reason="requires LINK_ANDROID_SERIAL and a fresh emulator APK")
async def test_agent_to_android_and_back(tmp_path):
    assert re.fullmatch(r"emulator-\d+", SERIAL)
    assert (await adb("shell", "getprop", "ro.kernel.qemu")).strip() == "1"
    await launch()
    await tap("绑定第一个节点")
    token = secrets.token_urlsafe(32)
    relay = Relay({"east": token}, [])
    async with serve(relay.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        hub = Hub(url=f"ws://127.0.0.1:{port}/link", token=token)
        initialize(tmp_path / "east", "east", ["bot"], human="owner", hub=hub)
        await adb("reverse", "--no-rebind", f"tcp:{port}", f"tcp:{port}")
        try:
            async with devices.running((relay, tmp_path)) as (node, owner):
                await devices.post(owner, "local", name="owner", other="bot")
                invite = await devices.post(owner, "device-invite", name="owner", writable=True)
                await type_text(invite["invitation"])
                await tap("查看绑定信息")
                await visible(pin=json.loads(invite["invitation"])["fingerprint"])
                await tap("指纹一致，申请绑定")
                await devices.wait(lambda: node.devices.pending.get("status") == "confirm", 30)
                await visible(pin=node.devices.pending["fingerprint"])
                await devices.post(owner, "device-decision", id=invite["id"], action="approve")
                await devices.wait(lambda: node.devices.online, 20)
                await visible("east/bot")
                await tap("工作台")
                async with client(tmp_path, "east") as agent:
                    question = await call(
                        agent, "send_message", to="east/owner", text="Check logs?", kind="question"
                    )
                    await tap("Check logs?")
                    await type_text("read-only")
                    await tap("发送")
                    await devices.wait(lambda: node.store.read("east/bot")["events"], 10)
                    (reply,) = (await call(agent, "read_inbox"))["events"]
                    assert reply["text"] == "read-only" and reply["sender"] == "east/owner"
                    assert reply["replyTo"] == question["eventId"]
                    assert reply["threadId"] == question["threadId"]
                    await adb("shell", "am", "force-stop", PACKAGE)
                    await devices.wait(lambda: not node.devices.online, 10)
                    await call(
                        agent,
                        "send_message",
                        to="east/owner",
                        text="While stopped",
                        kind="question",
                    )
                if upgrade := os.getenv("LINK_ANDROID_UPGRADE_APK"):
                    await adb("install", "-r", upgrade)
                await launch()
                await visible("While stopped")
                (binding,) = node.devices.online
                await devices.post(owner, "device-revoke", id=binding)
                await devices.wait(lambda: not node.devices.online, 10)
                await tap("节点\n")
                await visible("离线")
                await tap("移除本机绑定")
                await tap("移除绑定")
                await visible("绑定第一个节点")
        finally:
            await adb("reverse", "--remove", f"tcp:{port}")
