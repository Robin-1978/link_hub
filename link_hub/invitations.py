"""Opt-in rendezvous for two authenticated sockets. The hub never receives the invite key."""

import asyncio
import sqlite3
from contextlib import suppress

from websockets.exceptions import ConnectionClosed


async def first_or_close(awaitable, *sockets):
    work = asyncio.ensure_future(awaitable)
    tasks = [work, *(asyncio.create_task(ws.wait_closed()) for ws in sockets)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if work not in done:
            raise EOFError()
        return work.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class Invitations:
    def __init__(self, database):
        self.db = sqlite3.connect(database)
        self.db.execute("CREATE TABLE IF NOT EXISTS pairs(a TEXT, b TEXT, PRIMARY KEY(a,b))")
        self.waiting = {}
        self.offering = set()

    def paired(self, src, dst):
        return (
            self.db.execute("SELECT 1 FROM pairs WHERE a=? AND b=?", sorted((src, dst))).fetchone()
            is not None
        )

    async def handle(self, ws, src, action, slot):
        if action == "join":
            entry = self.waiting.get(slot)
            if not entry or entry[0] == src or entry[1].done():
                return await ws.close(1008, "invitation unavailable")
            entry[1].set_result((src, ws))
            # The host coroutine owns both streams until it closes the guest.
            return await ws.wait_closed()
        if src in self.offering or slot in self.waiting:
            return await ws.close(1008, "already waiting")
        self.offering.add(src)
        joined = asyncio.get_running_loop().create_future()
        self.waiting[slot] = (src, joined)
        try:
            with suppress(ConnectionClosed, EOFError, asyncio.TimeoutError):
                await asyncio.wait_for(self.exchange(ws, src, joined), timeout=300)
        finally:
            self.offering.remove(src)
            self.waiting.pop(slot, None)
            if joined.done() and not joined.cancelled():
                await joined.result()[1].close()

    async def exchange(self, host, src, joined):
        await host.send("ready")
        dst, guest = await first_or_close(joined, host)
        request = await asyncio.wait_for(first_or_close(guest.recv(), host), 10)
        if not isinstance(request, bytes) or len(request) > 8192:
            return
        # Bind the encrypted application message to the authenticated node name.
        await host.send(dst.encode() + b" " + request)
        decision = await first_or_close(host.recv(), guest)
        if decision == "reject":
            return await guest.send("rejected")
        if not isinstance(decision, bytes) or not 0 < len(decision) <= 8192:
            return
        await guest.send(src.encode() + b" " + decision)
        if await asyncio.wait_for(guest.recv(), 10) != "accept":
            return
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO pairs VALUES (?,?)", sorted((src, dst)))
        await asyncio.gather(host.send("paired"), guest.send("paired"))
