"""Private node files, single-instance lock and local MCP listener."""

import asyncio
import errno
import json
import os
import ssl
import tempfile
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

USE_LOOPBACK = os.name == "nt"

if os.name == "nt":
    import msvcrt

    from .windows import (
        create_home as create_home,
        private_directory as private_directory,
        require_private as require_private,
    )
else:
    import fcntl

    def create_home(home):
        home.mkdir(mode=0o700, parents=True, exist_ok=False)

    def private_directory(path):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.chmod(0o700)
        require_private(path)

    def require_private(home):
        if home.stat().st_mode & 0o077:
            raise PermissionError("node directory must be private (chmod 700)")


def save(path: Path, data: bytes):
    """Publish a complete file. Windows requires the source handle to be closed."""
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


@contextmanager
def node_lock(home, *, settle=0.5):
    with (home / "node.lock").open("a+b") as lock:
        if os.name == "nt":
            # A terminated venv launcher may exit just before its interpreter
            # releases the byte lock. Only acquire when Windows grants it.
            lock.seek(0)
            deadline = time.monotonic() + settle
            while True:
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN):
                        raise
                    if time.monotonic() >= deadline:
                        raise BlockingIOError("node is already running") from exc
                    time.sleep(0.025)
        else:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Closing this handle releases the lock, including on process termination.
        yield


def console_ready(home):
    if not (home / "console.url").is_file() or not (home / "node.lock").is_file():
        return False
    # A forced stop can leave both the endpoint and URL behind.
    try:
        with node_lock(home, settle=0):
            return False
    except BlockingIOError:
        return (home / "node.sock").exists()


@asynccontextmanager
async def local_server(home, node_id, handler):
    path = home / "node.sock"
    limit = 128 * 1024
    if USE_LOOPBACK:
        # Only the port changes on restart. MCP looks it up for each new RPC.
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.load_cert_chain(home / f"{node_id}.crt", home / "node.key")
        server = await asyncio.start_server(
            handler, "127.0.0.1", 0, ssl=ctx, ssl_handshake_timeout=5, limit=limit
        )
    else:
        if path.is_socket():
            path.unlink()
        server = await asyncio.start_unix_server(handler, path=str(path), limit=limit)
    async with server:
        try:
            if USE_LOOPBACK:
                endpoint = {"node": node_id, "port": server.sockets[0].getsockname()[1]}
                save(path, json.dumps(endpoint).encode())
            else:
                path.chmod(0o600)
            yield server
        finally:
            path.unlink(missing_ok=True)
