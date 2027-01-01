"""Offline installation shared by the Windows, Linux and macOS launchers."""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time
from pathlib import Path

BUNDLE = Path(__file__).resolve().parent


def verify_bundle(folder):
    files = {}
    for line in (folder / "SHA256SUMS").read_text(encoding="ascii").splitlines():
        digest, name = line.split("  ", 1)
        if Path(name).name != name or name in files:
            raise ValueError("Invalid bundle manifest")
        files[name] = digest
    actual = {p.name for p in folder.iterdir() if p.name not in ("SHA256SUMS", ".DS_Store")}
    if files.keys() != actual or not {"install_node.py", "README.md"} <= actual:
        raise ValueError("Extract a complete bundle to an empty directory")
    for name, digest in files.items():
        path = folder / name
        if (
            path.is_symlink()
            or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != digest
        ):
            raise ValueError(f"Damaged bundle file: {name}")
    target = sysconfig.get_platform()
    if sys.platform == "darwin":
        target = "macos-" + platform.machine()
    abi = f"{target} · Python {sys.version_info.major}.{sys.version_info.minor}"
    header = (folder / "README.md").read_text(encoding="utf-8").splitlines()[0]
    if not header.endswith(" · " + abi):
        raise ValueError(f"Package is for {header}. This computer uses {abi}.")


def stage(root):
    """Prepare the new venv completely before touching a running Node."""
    verify_bundle(BUNDLE)
    releases = root / "releases"
    releases.mkdir(mode=0o700, parents=True, exist_ok=True)
    release = Path(tempfile.mkdtemp(prefix="node-", dir=releases))
    exe = release / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    try:
        subprocess.run([sys.executable, "-I", "-m", "venv", release], check=True)
        pip = [exe, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
        subprocess.run(
            [
                *pip,
                "install",
                "--no-index",
                "--only-binary=:all:",
                "--find-links",
                BUNDLE,
                "link-node",
                "link-mcp",
            ],
            check=True,
        )
        subprocess.run([*pip, "check"], check=True)
    except BaseException:
        shutil.rmtree(release, ignore_errors=True)
        raise
    return exe


def status(home):
    result = subprocess.run(
        [sys.executable, "-I", "-m", "link_node", "status", home],
        capture_output=True,
        timeout=8,
        check=True,
    )
    return json.loads(result.stdout)


def check_idle(info, node_id):
    if not info["healthy"] or info["nodeId"] != node_id:
        raise RuntimeError("The running Node does not match this installation")
    if any(agent["state"] == "running" for agent in info["agents"].values()):
        raise RuntimeError("Node is busy. Finish active work and retry from a separate terminal.")


def require_independent_terminal():
    """Stopping a Node would also kill an installer launched by its own ACP worker."""
    if os.name == "nt":
        import win32com.client

        processes = win32com.client.GetObject(r"winmgmts:root\cimv2")
    pid = os.getppid()
    seen = set()
    while pid > 1 and pid not in seen:
        seen.add(pid)
        if os.name == "nt":
            rows = list(
                processes.ExecQuery(
                    f"SELECT ParentProcessId,CommandLine FROM Win32_Process WHERE ProcessId={pid}"
                )
            )
            if not rows:
                break
            pid, command = rows[0].ParentProcessId, rows[0].CommandLine or ""
        else:
            row = subprocess.run(
                ["ps", "-ww", "-p", str(pid), "-o", "ppid=", "-o", "args="],
                text=True,
                capture_output=True,
                check=False,
            ).stdout.split(maxsplit=1)
            if len(row) != 2:
                break
            pid, command = int(row[0]), row[1]
        if re.search(r'(?:^|[/\\\s])link_node(?:\.exe)?"?\s+serve\s', command):
            raise RuntimeError("Run the upgrade from a terminal outside the Node")


def wait_ready(target, home, node_id, version, timeout=40):
    from link_node.local import console_ready

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if target.running() and console_ready(home):
            try:
                info = status(home)
            except (OSError, subprocess.SubprocessError, ValueError):
                pass
            else:
                if info["nodeId"] != node_id or info["version"] != version:
                    raise RuntimeError("Unexpected Node identity or version after startup")
                if info["healthy"] and all(
                    item["state"] != "unavailable" for item in info["agents"].values()
                ):
                    return
        time.sleep(0.5)
    raise RuntimeError(f"Node {version} did not become ready")


def activate(args, root):
    # The staged interpreter supplies the actual CLI, its config validator and pywin32.
    from link_node.config import Config, initialize
    from link_node.local import node_lock, require_private
    from link_node.version import NODE_VERSION

    sys.path.append(str(BUNDLE))
    if os.name == "nt":
        from host_windows import discover, switch
    else:
        from host_unix import discover, switch

    with node_lock(root):
        target = discover(root, args.mode)
        if not target.home and target.running():
            raise RuntimeError("An unmanaged Node host is active. Check it before installing.")
        if args.upgrade and not target.home:
            raise RuntimeError("No managed installation found. Nothing was changed.")
        home = (args.home or target.home or Path.home() / ".link/node").expanduser().resolve()
        if not str(home).isprintable() or home == root.resolve():
            raise RuntimeError("Invalid Node data directory")
        if target.home and home != target.home.resolve():
            raise RuntimeError("The installed Node uses a different data directory")
        if not home.exists() and not target.home and args.node_id:
            initialize(home, args.node_id, args.agents, human=args.owner)
        if not (home / "node.json").is_file():
            raise RuntimeError("Missing node.json. Use a new directory and specify a Node ID.")
        require_private(home)
        cfg = Config.model_validate_json((home / "node.json").read_bytes())
        if args.node_id and args.node_id != cfg.nodeId:
            raise RuntimeError("Node ID differs from existing configuration")
        previous = None
        if target.running():
            require_independent_terminal()
            previous = status(home)
            check_idle(previous, cfg.nodeId)
        else:
            with node_lock(home):
                pass  # Refuse to take over a foreground or externally managed process.

        def ready():
            wait_ready(target, home, cfg.nodeId, NODE_VERSION)

        try:
            switch(target, root, home, Path(sys.executable), ready)
        except BaseException:
            if previous:
                wait_ready(target, home, cfg.nodeId, previous["version"])
                print(f"Previous Node {previous['version']} is running", file=sys.stderr)
            raise
        print(f"Link Node {NODE_VERSION} ready ({target.mode}). Data directory: {home}")
        print(f"Local CLI: {Path(sys.executable).parent / 'link_node'}")


def main():
    if os.name != "nt":
        os.umask(0o077)
        if os.geteuid() == 0:
            raise RuntimeError("Run as the Node owner. macOS requests sudo only for launchd.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("auto", "desktop", "service"), default="auto")
    parser.add_argument("--home", type=Path, default=os.getenv("LINK_NODE_HOME"))
    parser.add_argument("--node-id", default=os.getenv("LINK_NODE_ID"))
    parser.add_argument("--agents", nargs="*", default=os.getenv("LINK_NODE_AGENTS", "").split())
    parser.add_argument("--owner", default=os.getenv("LINK_NODE_OWNER", "owner"))
    parser.add_argument("--upgrade", action="store_true", help="require an existing installation")
    args = parser.parse_args()
    root = (
        Path(os.environ["LOCALAPPDATA"]) / "LinkNode"
        if os.name == "nt"
        else Path.home() / ".local/share/link-node"
    )
    staged = os.environ.pop("LINK_STAGED", None)
    if staged:
        if Path(staged) != Path(sys.prefix) or Path(staged).parent != root / "releases":
            raise RuntimeError("Unexpected staging environment")
        activate(args, root)
        return
    exe = stage(root)
    result = subprocess.run(
        [exe, "-I", "-B", __file__, *sys.argv[1:]],
        check=False,
        env={**os.environ, "LINK_STAGED": str(exe.parent.parent)},
    )
    sys.exit(result.returncode)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
