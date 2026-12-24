"""An authenticated rendezvous and byte relay. No agent or task dependencies."""

import argparse
import asyncio
import hmac
import json
import re
import sqlite3
import ssl
from http import HTTPStatus
from pathlib import Path

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from .directory import Directory, digest
from .invitations import Invitations


class Relay:
    def __init__(
        self, tokens: dict[str, str], pairs: list[list[str]], pairing_db=None, sponsors=None
    ):
        if (
            not tokens
            or any(
                not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", node)
                or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token)
                for node, token in tokens.items()
            )
            or len(set(tokens.values())) != len(tokens)
        ):
            raise ValueError("use unique node tokens of at least 32 URL-safe characters")
        self.tokens = tokens
        self.allowed = {frozenset((a, b)) for a, b in pairs}
        if any(len(p) != 2 or not p <= tokens.keys() for p in self.allowed):
            raise ValueError("each pair must contain two registered nodes")
        if sponsors is not None and (
            not isinstance(sponsors, list)
            or not pairing_db
            or any(not isinstance(n, str) or n not in tokens for n in sponsors)
        ):
            raise ValueError("sponsors requires pairingDb and registered static nodes")
        self.invites = Invitations(pairing_db) if pairing_db else None
        self.directory = Directory(self.invites, tokens, sponsors or []) if self.invites else None
        self.sockets: dict[tuple[str, str], ServerConnection] = {}
        self.waiters: dict[tuple[str, str], asyncio.Future] = {}
        self.devices = {}

    async def device(self, ws, key, listen):
        """A node registers an ephemeral route. Only a paired stream carries data."""
        if not listen:
            pending = self.devices.get(key)
            if not pending or pending[1].done():
                return await ws.close(1013, "route unavailable")
            peer, joined = pending
            joined.set_result(ws)
            try:
                await peer.send(b"connected")
            except ConnectionClosed:
                return
            return await self.forward(ws, peer)

        if key in self.devices:
            return await ws.close(1008, "route in use")
        joined = asyncio.get_running_loop().create_future()
        self.devices[key] = ws, joined
        closed = asyncio.create_task(ws.wait_closed())
        try:
            await asyncio.wait([joined, closed], return_when=asyncio.FIRST_COMPLETED)
            if joined.done():
                await self.forward(ws, joined.result())
        finally:
            self.devices.pop(key, None)
            closed.cancel()

    @staticmethod
    async def forward(ws, peer):
        try:
            async for data in ws:
                if not isinstance(data, bytes):
                    await ws.close(1003, "binary only")
                    break
                await asyncio.wait_for(peer.send(data), timeout=15)
        except (ConnectionClosed, asyncio.TimeoutError):
            pass
        finally:
            await peer.close(1001, "peer disconnected")

    async def handle(self, ws: ServerConnection):
        req = ws.request
        if req.headers.get_all("Origin"):
            return await ws.close(1008, "invalid endpoint")
        auth = req.headers.get_all("Authorization")
        match = re.fullmatch(r"/link/([a-z0-9-]+)/([a-z0-9-]+)(?:/([a-f0-9]{64}|v1))?", req.path)
        if not match:
            return await ws.close(1008, "invalid endpoint")
        src, dst, slot = match.groups()
        if slot == "v1" and dst == "enroll" and self.directory and len(auth) == 1:
            return await self.directory.enroll(ws, src, auth[0])
        if slot and slot != "v1" and dst == "attach":
            if len(auth) != 1 or not re.fullmatch(r"Bearer [a-zA-Z0-9_-]{43}", auth[0]):
                return await ws.close(1008, "not authorized")
            if not hmac.compare_digest(digest(auth[0][7:]), slot):
                return await ws.close(1008, "not authorized")
            return await self.device(ws, (src, slot), False)
        token = self.tokens.get(src)
        expected = digest(token) if token else self.directory and self.directory.credential(src)
        if (
            not expected
            or len(auth) != 1
            or not re.fullmatch(r"Bearer [A-Za-z0-9_-]{32,128}", auth[0])
            or not hmac.compare_digest(digest(auth[0][7:]), expected)
        ):
            return await ws.close(1008, "not authorized")

        if slot == "v1":
            if self.directory and dst in {"control", "sponsor"}:
                return await getattr(self.directory, dst)(ws, src)
            return await ws.close(1008, "directory disabled")
        if slot:
            if self.directory and dst in {"request", "answer"}:
                return await getattr(self.directory, dst)(ws, src, slot)
            if dst == "listen":
                return await self.device(ws, (src, slot), True)
            if self.invites and dst in {"invite", "join"}:
                return await self.invites.handle(ws, src, dst, slot)
            return await ws.close(1008, "invitations disabled")
        if (
            (dst not in self.tokens and not (self.directory and self.directory.credential(dst)))
            or src == dst
            or (
                frozenset((src, dst)) not in self.allowed
                and not (self.invites and self.invites.paired(src, dst))
            )
        ):
            return await ws.close(1008, "not authorized")

        key = src, dst
        if key in self.sockets:
            return await ws.close(1008, "already connected")
        self.sockets[key] = ws
        partner = None
        try:
            waiting = self.waiters.pop((dst, src), None)
            if waiting and not waiting.done():
                partner = self.sockets[dst, src]
                waiting.set_result(ws)
            else:
                joined = self.waiters[key] = asyncio.get_running_loop().create_future()
                closed = asyncio.create_task(ws.wait_closed())
                try:
                    await asyncio.wait(
                        [joined, closed], timeout=30, return_when=asyncio.FIRST_COMPLETED
                    )
                    if not joined.done():
                        return
                    partner = joined.result()
                finally:
                    closed.cancel()

            await self.forward(ws, partner)
        except (ConnectionClosed, asyncio.TimeoutError):
            pass
        finally:
            self.waiters.pop(key, None)
            self.sockets.pop(key)


def health(connection, request):
    if request.path == "/healthz":
        return connection.respond(HTTPStatus.OK, "ok\n")
    return None


def listener(config):
    if not isinstance(config, dict) or not isinstance(config.get("tokens"), dict):
        raise ValueError("expected a tokens object")
    pairs = config.get("pairs", [])
    if not isinstance(pairs, list) or any(
        not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(n, str) for n in pair)
        for pair in pairs
    ):
        raise ValueError("expected a list of node pairs")
    if not all(isinstance(token, str) for token in config["tokens"].values()):
        raise ValueError("expected a string token for each node")
    host = config.get("host", "127.0.0.1")
    port = config.get("port", 8765)
    if not isinstance(host, str) or not host or type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("expected a host and a port between 1 and 65535")
    if ("cert" in config) != ("key" in config):
        raise ValueError("provide both cert and key")
    tls = None
    if "cert" in config:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(config["cert"], config["key"], password=b"")
    elif host not in {"127.0.0.1", "::1"}:
        raise ValueError("public listeners require a TLS certificate and key")
    relay = Relay(config["tokens"], pairs, config.get("pairingDb"), config.get("sponsors"))
    return relay, host, port, tls


async def run(config, *, check=False):
    relay, host, port, tls = listener(config)
    try:
        if check:
            print("Link Hub configuration OK")
            return
        async with serve(
            relay.handle,
            host,
            port,
            ssl=tls,
            process_request=health,
            compression=None,
            max_size=131072,
            max_queue=8,
            close_timeout=2,
        ) as server:
            await server.serve_forever()
    finally:
        if relay.invites:
            relay.invites.db.close()


def main():
    parser = argparse.ArgumentParser(description="Link Hub encrypted WebSocket relay")
    parser.add_argument("config", type=Path)
    parser.add_argument("--check", action="store_true", help="load configuration without listening")
    args = parser.parse_args()
    try:
        asyncio.run(run(json.loads(args.config.read_text()), check=args.check))
    except (ValueError, TypeError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
