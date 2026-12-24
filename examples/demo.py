"""Run all three programs with isolated node homes and real MCP stdio clients."""

import argparse
import asyncio
import json
import os
import secrets
import shutil
import site
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from mcp import Client, StdioServerParameters, stdio_client

if __package__:
    from ._workspace import demo_workspace
else:
    from _workspace import demo_workspace


def command(module, *args):
    return [sys.executable, "-m", module, *map(str, args)]


def use_opencode(home, runner, model, port):
    """Select a local model or an explicitly requested Go model via the OpenCode CLI."""
    executable = shutil.which("opencode")
    if not executable:
        raise RuntimeError("OpenCode CLI v2 is required for --opencode")
    del runner["argv"]
    runner.update(adapter="opencode", executable=executable)
    runner["timeout"] = 360
    for key in (
        "OPENCODE_DISABLE_MODELS_FETCH",
        "OPENCODE_DISABLE_AUTOUPDATE",
        "OPENCODE_DISABLE_TELEMETRY",
    ):
        os.environ[key] = "true"
        runner["passEnv"].append(key)
    config = {
        "model": "local/" + model,
        "providers": {
            "local": {
                "name": "Link Hub local",
                "package": "@opencode/ai/providers/openai-compatible",
                "settings": {"baseURL": f"http://127.0.0.1:{port}/v1", "apiKey": "unused-local"},
                "models": {
                    model: {
                        "name": model,
                        "capabilities": {"tools": True},
                        "limit": {"context": 12288, "output": 1024},
                    }
                },
            }
        },
        "permissions": [
            {"action": "*", "resource": "*", "effect": "deny"},
            {"action": "link_*", "resource": "*", "effect": "allow"},
        ],
    }
    if model.startswith("opencode-go/"):
        config.pop("providers")
        config["model"] = model
        # Let the installed CLI resolve its own saved login; never copy a credential.
        os.environ.setdefault("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))
        runner["passEnv"].append("XDG_DATA_HOME")
    (home / "opencode.json").write_text(json.dumps(config, indent=2))


def setup(directory, acp=False, model=None, model_port=8192, opencode=None, direct=False):
    model_args = [model, str(model_port)] if model else []
    directory.mkdir(mode=0o700)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    pairs = [["alpha", "beta"]]
    if acp:
        pairs.append(["beta", "gamma"])
    nodes = sorted({name for pair in pairs for name in pair})
    tokens = {n: secrets.token_urlsafe(32) for n in nodes}
    (directory / "hub.json").write_text(
        json.dumps({"tokens": tokens, "pairs": pairs, "port": port}, indent=2)
    )
    for n in tokens:
        subprocess.run(command("link_node", "init", directory / n, n, "bot"), check=True)
    for n in nodes:
        home = directory / n
        filename = home / "node.json"
        cfg = json.loads(filename.read_text())
        cfg["hub"] = {"url": f"ws://127.0.0.1:{port}/link", "token": tokens[n]}
        agent = cfg["agents"]["bot"]
        for pair in pairs:
            if n not in pair:
                continue
            peer = next(member for member in pair if member != n)
            agent["contacts"][f"{peer}/bot"] = ["count"] if not acp else []
            shutil.copyfile(directory / peer / f"{peer}.crt", home / "peers" / f"{peer}.crt")
        if not direct:
            cfg["direct"] = {"peers": [], "devices": False}
        if n == "beta" and acp:
            # Source checkout or separately installed wheel. Only the demo uses this bootstrap.
            bridge = Path(__file__).resolve().parents[1] / "link_mcp" / "__main__.py"
            cli = [sys.executable, str(bridge)] if bridge.is_file() else command("link_mcp")
            agent["contacts"]["alpha/bot"] = ["review"]
            agent["runner"] = {
                "kind": "acp",
                "auto": ["review"],
                "argv": [sys.executable, str(Path(__file__).resolve().with_name("reviewer.py"))],
                "passEnv": ["PYTHONUSERBASE"],
                "linkMcp": {"argv": cli, "contacts": {"gamma/bot": ["lookup"]}},
            }
            if opencode:
                use_opencode(home, agent["runner"], opencode, model_port)
        elif n == "gamma":
            agent["contacts"]["beta/bot"] = ["lookup"]
            agent["runner"] = {
                "kind": "json",
                "auto": ["lookup"],
                "argv": [sys.executable, str(Path(__file__).resolve().with_name("lookup.py"))],
            }
        elif n == "beta":
            agent["runner"] = {
                "kind": "json",
                "auto": ["count"],
                "argv": [sys.executable, str(Path(__file__).resolve().with_name("count.py"))],
            }
        if model_args and agent["runner"]:
            agent["runner"]["argv"].extend(model_args)
            agent["runner"]["timeout"] = 360
        filename.write_text(json.dumps(cfg, indent=2))
    return nodes


def client(directory, node, mode="auto", *, agent="bot"):
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "link_mcp", str(directory / node / f"mcp-{agent}.json")]
    )
    return Client(stdio_client(params), mode=mode, read_timeout_seconds=10)


async def call(c, tool, **args):
    result = await c.call_tool(tool, args)
    if result.is_error:
        raise RuntimeError(str(result.content))
    return result.structured_content


async def wait_event(c, kind, timeout=10, **fields):
    deadline = asyncio.get_running_loop().time() + timeout
    cursor = 0
    while asyncio.get_running_loop().time() < deadline:
        inbox = await call(c, "read_inbox", cursor=cursor)
        cursor = inbox["nextCursor"]
        for event in inbox["events"]:
            if event["kind"] == kind and all(event.get(k) == v for k, v in fields.items()):
                return event
            if event["kind"] in {"blocked", "canceled"} and event.get("replyTo") == fields.get(
                "replyTo"
            ):
                raise RuntimeError(event["text"])
        await asyncio.sleep(0.1)
    raise TimeoutError(f"missing {kind} event")


async def exercise(path):
    # Start the two MCP clients as separate processes, using both protocol generations.
    async with client(path, "alpha") as a, client(path, "beta", "legacy") as b:
        print("MCP tools:", ", ".join(t.name for t in (await a.list_tools()).tools))
        sent = await call(
            a, "request_task", to="beta/bot", capability="count", text="Count characters"
        )
        print("alpha → beta", sent)
        ref = sent["eventId"]
        question = await wait_event(a, "question", replyTo=ref)
        print("beta → alpha", question["text"])
        await call(
            a,
            "send_message",
            to="beta/bot",
            threadId=sent["threadId"],
            caseId=sent["caseId"],
            replyTo=question["eventId"],
            text="Link Hub",
        )
        result = await wait_event(a, "result", replyTo=ref)
        assert result["text"] == "8 characters"
        print("beta → alpha", result["text"])

        # The other party can delegate as well. Alpha has no auto-runner.
        back = await call(
            b,
            "request_task",
            to="alpha/bot",
            capability="count",
            text="Count the word hello",
            caseId=sent["caseId"],
        )
        task = await wait_event(a, "request_task", eventId=back["eventId"])
        claim = await call(
            a, "claim_task", taskId=task["eventId"], expectedVersion=task["task"]["version"]
        )
        await call(
            a, "submit_result", taskId=task["eventId"], claim=claim["claim"], text="5 characters"
        )
        reply = await wait_event(b, "result", replyTo=task["eventId"])
        assert reply["text"] == "5 characters"
        print("alpha → beta", reply["text"])


async def exercise_acp(path, timeout=30):
    async with client(path, "alpha") as a:
        sent = await call(
            a,
            "request_task",
            to="beta/bot",
            capability="review",
            text="Ask gamma/bot via lookup for the public build tag of the demo project. "
            "Return only the confirmed tag.",
        )
        print("alpha → beta: review")
        result = await wait_event(a, "result", timeout, replyTo=sent["eventId"])
    # Inspect the independent recipient's record. Only the ACP agent can make this request.
    async with client(path, "gamma") as c:
        events = (await call(c, "get_case", caseId=sent["caseId"]))["events"]
    children = [e for e in events if e["kind"] == "request_task"]
    if len(children) != 1:
        raise RuntimeError(f"Expected one verified delegation at gamma, got {len(children)}")
    child = children[0]
    proof = next(
        (e for e in events if e["kind"] == "result" and e["replyTo"] == child["eventId"]), None
    )
    if not proof:
        raise RuntimeError("Gamma hasn't confirmed the build tag")
    assert child["sender"] == "beta/bot" and child["capability"] == "lookup"
    assert child["threadId"] == sent["threadId"] and child["replyTo"] == sent["eventId"]
    assert child["eventId"] != sent["eventId"] and result["sender"] == "beta/bot"
    print("beta → gamma: lookup via ACP + MCP")
    print("gamma → beta:", proof["text"])
    print("beta → alpha:", result["text"])
    if result["text"].strip() != proof["text"]:
        raise RuntimeError("Beta's final answer did not exactly match Gamma's build tag")
    print("PASS: ACP → MCP delegation")


async def wait_direct(path):
    # Beta is paired with every other node in both demo topologies.
    async with client(path, "beta") as b:
        deadline = asyncio.get_running_loop().time() + 25
        while asyncio.get_running_loop().time() < deadline:
            peers = (await call(b, "list_peers"))["peers"]
            if peers and all(p["path"] == "direct" for p in peers):
                return
            await asyncio.sleep(0.2)
        raise TimeoutError("No direct path. Check the link-node installation and UDP connectivity.")


def main():
    parser = argparse.ArgumentParser(description="Exercise Link nodes or create a local demo setup")
    parser.add_argument(
        "--init", type=Path, help="write profiles to a new private directory and exit"
    )
    parser.add_argument("--acp", action="store_true", help="run a three-agent ACP + MCP demo")
    parser.add_argument(
        "--direct",
        action="store_true",
        help="enable direct WebRTC, then stop the relay before sending",
    )
    parser.add_argument(
        "--reconnect",
        action="store_true",
        help="also restart every node with the relay offline (implies --direct)",
    )
    models = parser.add_mutually_exclusive_group()
    models.add_argument(
        "--model", metavar="MODEL", help="run Beta and Gamma against local llama.cpp"
    )
    models.add_argument(
        "--opencode", metavar="MODEL", help="use OpenCode v2 with local llama.cpp as Beta"
    )
    models.add_argument(
        "--opencode-go",
        metavar="MODEL",
        help="use a signed-in OpenCode Go account for the synthetic Beta task (consumes quota)",
    )
    parser.add_argument("--model-port", type=int, default=8192)
    args = parser.parse_args()
    if args.reconnect:
        if args.init:
            parser.error("--reconnect requires the temporary demo")
        args.direct = True
    if args.opencode_go:
        if args.init:
            parser.error("--opencode-go only runs in the temporary demo")
        args.opencode = "opencode-go/" + args.opencode_go.removeprefix("opencode-go/")
    elif args.opencode and args.opencode.startswith("opencode-go/"):
        parser.error("use --opencode-go to explicitly enable the Go account")
    use_model = bool(args.model or args.opencode)
    acp = args.acp or use_model
    os.environ.setdefault("PYTHONUSERBASE", site.getuserbase())
    if args.init:
        setup(args.init.resolve(), acp, args.model, args.model_port, args.opencode, args.direct)
        return
    with demo_workspace() as tmp, ExitStack() as stack:
        path = tmp / "lab"
        nodes = setup(path, acp, args.model, args.model_port, args.opencode, args.direct)

        def start(*args):
            p = subprocess.Popen(command(*args))
            stack.callback(p.wait, timeout=5)
            stack.callback(p.terminate)
            return p

        def start_nodes():
            processes = [start("link_node", "serve", path / name) for name in nodes]
            # On Windows creating the private TCP endpoint can outlast MCP startup.
            deadline = time.monotonic() + 20
            while not all((path / name / "node.sock").exists() for name in nodes):
                if any(p.poll() is not None for p in processes) or time.monotonic() >= deadline:
                    raise RuntimeError("Node endpoint failed to start")
                time.sleep(0.05)
            return processes

        hub = start("link_hub", path / "hub.json")
        processes = start_nodes()
        if args.direct:
            asyncio.run(wait_direct(path))
            hub.terminate()
            hub.wait(timeout=5)
            print("Direct connections ready, relay stopped")
        if args.reconnect:
            for node in processes:
                node.terminate()
            for node in processes:
                node.wait(timeout=5)
            start_nodes()
            asyncio.run(wait_direct(path))
            print("PASS: all nodes restarted and reconnected with relay offline")
        if acp:
            asyncio.run(exercise_acp(path, timeout=375 if use_model else 30))
            return
        asyncio.run(exercise(path))
        print("PASS: both directions")


if __name__ == "__main__":
    main()
