"""Offer WebRTC only inside an approved device's mutually authenticated session."""

import asyncio
import logging

from websockets.exceptions import WebSocketException

from . import _protocol as rpc
from .device_api import error, response

log = logging.getLogger(__name__)
DISCONNECT = (EOFError, OSError, WebSocketException, ValueError, TypeError, asyncio.TimeoutError)


class DeviceRoutes:
    def __init__(self, node, ident, relay, authenticate):
        self.node = node
        self.ident = ident
        self.authenticate = authenticate
        self.relay = self.active = relay
        self.readers = {asyncio.create_task(relay.read()): relay}
        self.replies = {}
        self.upgrade = None
        self.pipe = None

    async def offer(self, channel, packet):
        try:
            request = rpc.Request.model_validate(packet)
        except ValueError:
            return await self.send(channel, error(None, rpc.INVALID_REQUEST))
        try:
            offer = rpc.DeviceOffer.model_validate(request.params)
        except ValueError:
            return await self.send(channel, error(request.id, rpc.INVALID_PARAMS))
        if (
            channel is not self.relay
            or self.pipe
            or self.upgrade
            or not self.node.cfg.routing.devices
        ):
            return await self.send(channel, error(request.id, rpc.INVALID_PARAMS))
        self.upgrade = asyncio.create_task(self._negotiate(request.id, offer.sdp))

    async def _negotiate(self, ident, sdp):
        pipe = None
        answered = False
        accepted = False
        try:
            from .direct import Pipe

            pipe = Pipe(self.node.cfg.routing.stun)
            answer = await asyncio.wait_for(pipe.answer(sdp), 9)
            if len(answer) > 32768:
                raise ValueError("oversized answer")
            await self.relay.send(response(ident, {"sdp": answer}))
            answered = True
            await asyncio.wait_for(pipe.wait_open(), 15)
            direct = await asyncio.wait_for(self.authenticate(pipe), 10)
            accepted = True
            return pipe, direct
        except Exception as exc:  # noqa: BLE001 - Keep relay available on any ICE implementation error.
            # Never log SDP, addresses, or credentials. Keep servicing relay RPCs.
            log.info("device direct negotiation unavailable (%s)", type(exc).__name__)
            if not answered:
                await self.relay.send(error(ident, rpc.INVALID_PARAMS))
        finally:
            if pipe and not accepted:
                from .direct import close_pipe

                await close_pipe(pipe)

    def _select(self, channel):
        if channel is self.active:
            return
        self.active = channel
        if channel is self.relay:
            self.node.devices.direct.discard(self.ident)
        else:
            self.node.devices.direct.add(self.ident)
        self.node.devices.revision += 1

    async def _drop(self, channel):
        for task, source in list(self.readers.items()):
            if source is channel:
                del self.readers[task]
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        if channel is not self.relay and self.pipe:
            from .direct import close_pipe

            await close_pipe(self.pipe)
            self.pipe = None
        if not self.readers:
            raise EOFError()
        self._select(next(iter(self.readers.values())))

    async def send(self, channel, packet):
        try:
            await channel.send(packet)
        except DISCONNECT:
            # A write may already have executed. Never replay it on a new path.
            await self._drop(channel)

    async def poll(self, timeout):
        # One reader and one response writer per path. A slow provider must
        # not prevent receiving a snapshot, permission answer or interrupt.
        tasks = [*self.readers, *self.replies]
        if self.upgrade:
            tasks.append(self.upgrade)
        done, _ = await asyncio.wait(tasks, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        if self.upgrade in done:
            task, self.upgrade = self.upgrade, None
            done.remove(task)
            result = task.result()
            if result:
                self.pipe, direct = result
                self.readers[asyncio.create_task(direct.read())] = direct
        if not done:
            return None
        for task in done:
            if task in self.replies:
                source = self.replies.pop(task)
                if source in self.readers.values():
                    return source, task
                task.result()  # Never move a lost response to the other path.
                return None
        task = done.pop()
        source = self.readers.pop(task)
        try:
            packet = task.result()
        except DISCONNECT:
            await self._drop(source)
            return None
        self.readers[asyncio.create_task(source.read())] = source
        if source is not self.relay:
            self._select(source)
        return source, packet

    async def close(self):
        self.node.devices.direct.discard(self.ident)
        tasks = [*self.readers, *self.replies]
        if self.upgrade:
            tasks.append(self.upgrade)
        for task in tasks:
            task.cancel()
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)
        if self.upgrade and isinstance(outcomes[-1], tuple):
            self.pipe = outcomes[-1][0]
        if self.pipe:
            from .direct import close_pipe

            await close_pipe(self.pipe)
