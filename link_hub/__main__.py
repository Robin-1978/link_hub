"""An authenticated rendezvous and byte relay. No agent or task dependencies."""

import argparse
import asyncio
import hmac
import json
import re
import ssl
from pathlib import Path

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed


class Relay:
    def __init__(self, tokens: dict[str, str], pairs: list[list[str]]):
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
        if not self.allowed or any(len(p) != 2 or not p <= tokens.keys() for p in self.allowed):
            raise ValueError("each pair must contain two registered nodes")
        self.sockets: dict[tuple[str, str], ServerConnection] = {}
        self.waiters: dict[tuple[str, str], asyncio.Future] = {}

    async def handle(self, ws: ServerConnection):
        req = ws.request
        match = re.fullmatch(r"/link/([a-z0-9-]+)/([a-z0-9-]+)", req.path)
        if not match or req.headers.get_all("Origin"):
            return await ws.close(1008, "invalid endpoint")
        src, dst = match.groups()
        auth = req.headers.get_all("Authorization")
        if (
            frozenset((src, dst)) not in self.allowed
            or len(auth) != 1
            or not auth[0].isascii()
            or not hmac.compare_digest(auth[0], "Bearer " + self.tokens[src])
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

            async for data in ws:
                if not isinstance(data, bytes):
                    await ws.close(1003, "binary only")
                    break
                await asyncio.wait_for(partner.send(data), timeout=15)
        except (ConnectionClosed, asyncio.TimeoutError):
            pass
        finally:
            self.waiters.pop(key, None)
            self.sockets.pop(key)
            if partner:
                await partner.close(1001, "peer disconnected")


async def run(config):
    relay = Relay(config["tokens"], config["pairs"])
    host = config.get("host", "127.0.0.1")
    tls = None
    if "cert" in config:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(config["cert"], config["key"])
    elif host not in {"127.0.0.1", "::1"}:
        raise ValueError("public listeners require a TLS certificate and key")
    async with serve(
        relay.handle,
        host,
        config.get("port", 8765),
        ssl=tls,
        compression=None,
        max_size=131072,
        max_queue=8,
        close_timeout=2,
    ) as server:
        await server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description="Link Hub encrypted WebSocket relay")
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    try:
        asyncio.run(run(json.loads(args.config.read_text())))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
