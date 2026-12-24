"""Two isolated owner consoles. No model access or pre-paired contacts."""

import json
import secrets
import signal
import socket
import subprocess
import sys
import time
from contextlib import ExitStack

if __package__:
    from ._workspace import demo_workspace
else:
    from _workspace import demo_workspace


def main():
    with demo_workspace() as home, ExitStack() as stack:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        tokens = {n: secrets.token_urlsafe(32) for n in ["alpha", "beta"]}
        config = {
            "port": port,
            "tokens": tokens,
            "pairs": [],
            "pairingDb": str(home / "pairs.sqlite"),
        }
        path = home / "hub.json"
        path.write_text(json.dumps(config))
        processes = []

        def start(module, *args):
            proc = subprocess.Popen([sys.executable, "-m", module, *args])
            processes.append(proc)
            stack.callback(proc.wait, timeout=8)
            stack.callback(proc.terminate)

        start("link_hub", path)
        for name, token in tokens.items():
            directory = home / name
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "link_node",
                    "init",
                    directory,
                    name,
                    "bot",
                    "--human",
                    "owner",
                ],
                check=True,
            )
            path = directory / "node.json"
            cfg = json.loads(path.read_text())
            cfg["hub"] = {"url": f"ws://127.0.0.1:{port}/link", "token": token}
            path.write_text(json.dumps(cfg))
            start("link_node", "serve", directory, "--web", "0")
        deadline = time.monotonic() + 15
        while any(not (home / n / "console.url").exists() for n in tokens):
            if time.monotonic() > deadline or any(p.poll() is not None for p in processes):
                raise SystemExit("Console startup failed")
            time.sleep(0.1)
        print("Private demo links (do not share)")
        for name in tokens:
            print(name, (home / name / "console.url").read_text().strip(), flush=True)
        print("Press Ctrl+C to stop the demo and remove temporary data.", flush=True)
        while all(p.poll() is None for p in processes):
            time.sleep(0.5)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        main()
    except KeyboardInterrupt:
        pass
