"""Private Hub membership, persistent contact numbers and online introductions."""

import asyncio
import hashlib
import hmac
import json
import re
import secrets
import time
from collections import deque
from contextlib import suppress

from websockets.exceptions import ConnectionClosed

from .invitations import first_or_close


def digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


class Directory:
    def __init__(self, invites, tokens, sponsors):
        self.invites = invites
        self.db = invites.db
        self.sponsors = set(sponsors)
        self.online = {}
        self.pending = {}
        self.busy = set()
        self.attempts = {}
        self.tickets = {}
        with self.db:
            self.db.execute("""CREATE TABLE IF NOT EXISTS members(
                node TEXT PRIMARY KEY, number TEXT NOT NULL UNIQUE, credential TEXT UNIQUE,
                sponsor TEXT)""")
            for name in tokens:
                if self.credential(name):
                    raise ValueError("static token conflicts with an enrolled node")
                if not self.number(name):
                    self.add(name)

    def add(self, name, credential=None, sponsor=None):
        while True:
            digits = f"{secrets.randbelow(100000000):08d}"
            number = digits[:4] + "-" + digits[4:]
            if not self.resolve(number):
                break
        self.db.execute("INSERT INTO members VALUES (?,?,?,?)", (name, number, credential, sponsor))

    def number(self, name):
        row = self.db.execute("SELECT number FROM members WHERE node=?", (name,)).fetchone()
        return row[0] if row else None

    def credential(self, name):
        row = self.db.execute("SELECT credential FROM members WHERE node=?", (name,)).fetchone()
        return row[0] if row else None

    def resolve(self, number):
        row = self.db.execute("SELECT node FROM members WHERE number=?", (number,)).fetchone()
        return row[0] if row else None

    async def sponsor(self, ws, src):
        if src not in self.sponsors:
            return await ws.close(1008, "enrollment disabled")
        ticket = secrets.token_urlsafe(32)
        self.tickets[src] = digest(ticket), time.monotonic() + 300
        await ws.send(ticket)

    async def enroll(self, ws, name, auth):
        match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", auth)
        if not match:
            return await ws.close(1008, "not authorized")
        proof = digest(match[1])
        sponsor = next(
            (s for s, (d, _) in self.tickets.items() if hmac.compare_digest(d, proof)), None
        )
        if not sponsor or self.tickets[sponsor][1] <= time.monotonic():
            return await ws.close(1008, "not authorized")
        # Only a valid invitation may check a name. Removed identities remain reserved.
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", name) or self.number(name):
            return await ws.close(1008, "name unavailable")
        with suppress(ConnectionClosed, asyncio.TimeoutError):
            credential = await asyncio.wait_for(ws.recv(), 5)
            # Check and consume without yielding: concurrent scans cannot spend one ticket twice.
            current = self.tickets.get(sponsor)
            if (
                not current
                or current[0] != proof
                or current[1] <= time.monotonic()
                or not isinstance(credential, str)
                or not re.fullmatch("[0-9a-f]{64}", credential)
                or self.number(name)
                or self.db.execute(
                    "SELECT 1 FROM members WHERE credential=?", (credential,)
                ).fetchone()
            ):
                return await ws.close(1008, "enrollment failed")
            with self.db:
                self.add(name, credential, sponsor)
            del self.tickets[sponsor]
            await ws.send("enrolled")

    async def control(self, ws, src):
        if src in self.online:
            return await ws.close(1008, "already online")
        self.online[src] = ws
        try:
            await ws.send(json.dumps({"number": self.number(src), "sponsor": src in self.sponsors}))
            await ws.wait_closed()
        finally:
            self.online.pop(src, None)

    async def answer(self, ws, src, key):
        entry = self.pending.get(key)
        if not entry or entry[0] != src or entry[1].done():
            return await ws.close(1008, "request unavailable")
        entry[1].set_result(ws)
        await ws.wait_closed()

    async def request(self, ws, src, key):
        # The relay knows the authenticated node names, never a list of their Agents.
        if src in self.busy or key in self.pending:
            return await ws.close(1013, "busy")
        attempts = self.attempts.setdefault(src, deque())
        now = time.monotonic()
        while attempts and attempts[0] < now - 60:
            attempts.popleft()
        if len(attempts) >= 10:
            return await ws.close(1013, "rate limited")
        attempts.append(now)
        with suppress(ConnectionClosed, EOFError, asyncio.TimeoutError):
            target = await asyncio.wait_for(ws.recv(), 5)
            if not isinstance(target, str) or len(target) > 63:
                return
            dst = self.resolve(target) or target
            control = self.online.get(dst)
            if (
                not control
                or src == dst
                or src in self.busy
                or dst in self.busy
                or key in self.pending
            ):
                return await ws.close(1013, "unavailable")
            ready = asyncio.get_running_loop().create_future()
            self.pending[key] = dst, ready
            self.busy.update((src, dst))
            try:
                await ws.send(dst)
                await control.send(
                    json.dumps({"request": key, "from": src, "number": self.number(src)})
                )
                host = await asyncio.wait_for(first_or_close(ready, ws, control), 10)
                # The recipient is the approving host in the existing two-party commit.
                guest = asyncio.get_running_loop().create_future()
                guest.set_result((src, ws))
                await asyncio.wait_for(self.invites.exchange(host, dst, guest), 300)
            finally:
                self.pending.pop(key, None)
                self.busy.difference_update((src, dst))
                if ready.done() and not ready.cancelled():
                    await ready.result().close()
