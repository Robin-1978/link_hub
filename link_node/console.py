"""Optional loopback UI. Admin authority stays separate from all agent credentials."""

import asyncio
import hmac
import logging
import secrets
from pathlib import Path

from aiohttp import web
from pydantic import ValidationError

from .local import save

ROOT = Path(__file__).with_name("web")
HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; object-src 'none'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'none'; img-src 'self' data:"
    ),
}


class Console:
    def __init__(self, node):
        self.node = node
        self.key = secrets.token_urlsafe(32)
        self.host = None
        self.url_file = node.home / "console.url"
        self.management = node.management

    @web.middleware
    async def guard(self, request, handler):
        if (
            request.headers.getall("Host", []) != [self.host]
            or request.headers.getall("Origin", []) not in ([], ["http://" + self.host])
            or request.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none")
        ):
            raise web.HTTPForbidden()
        if request.path.startswith("/api/"):
            auth = request.headers.get("Authorization", "")
            if not auth.isascii() or not hmac.compare_digest(auth, "Bearer " + self.key):
                raise web.HTTPUnauthorized()
        try:
            response = await handler(request)
        except (ValidationError, KeyError, TypeError, UnicodeError):
            response = web.json_response({"error": "参数无效或与现有授权冲突"}, status=400)
        except ValueError as exc:
            response = web.json_response({"error": str(exc)}, status=400)
        if not response.prepared:
            response.headers.update(HEADERS)
        return response

    async def asset(self, request):
        return web.FileResponse(ROOT / (request.path[1:] or "index.html"))

    async def state(self, request):
        return web.json_response(
            self.management.owner_snapshot(
                request.query.get("name"), request.query.get("peer"), request.query.get("threadId")
            )
        )

    async def threads(self, request):
        before = request.query.get("before")
        return web.json_response(
            self.management.threads(
                request.query["name"], request.query["peer"], before=int(before) if before else None
            )
        )

    async def changes(self, request):
        # Notify only on changes. A new stream always refreshes the snapshot.
        stream = web.StreamResponse(headers={**HEADERS, "Content-Type": "text/event-stream"})
        await stream.prepare(request)
        previous = None
        quiet = 0
        try:
            while request.transport and not request.transport.is_closing():
                version = (
                    self.node.store.db.total_changes,
                    dict(self.node.paths),
                    dict(self.management.pairing.state),
                    self.node.membership.state,
                    self.management.revision,
                    self.node.devices.revision,
                )
                if previous != version:
                    await stream.write(b"data: refresh\n\n")
                    previous, quiet = version, 0
                elif quiet >= 30:
                    await stream.write(b": keepalive\n\n")
                    quiet = 0
                quiet += 1
                await asyncio.sleep(0.5)
        except ConnectionError:
            pass
        return stream

    async def action(self, request):
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        payload = await request.read()
        operation = request.match_info["operation"]
        try:
            result = await self.management.local_action(operation, payload)
        except LookupError as exc:
            raise web.HTTPNotFound() from exc
        return web.json_response(result)

    async def run(self, port):
        app = web.Application(middlewares=[self.guard], client_max_size=64 * 1024)
        for path in ["/", "/app.js", "/app.css"]:
            app.router.add_get(path, self.asset)
        app.router.add_get("/api/state", self.state)
        app.router.add_get("/api/threads", self.threads)
        app.router.add_get("/api/events", self.changes, allow_head=False)
        app.router.add_post("/api/{operation}", self.action)
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=1, handler_cancellation=True)
        await runner.setup()
        try:
            site = web.TCPSite(runner, "127.0.0.1", port)
            await site.start()
            self.host = f"127.0.0.1:{runner.addresses[0][1]}"
            save(self.url_file, f"http://{self.host}/#{self.key}\n".encode())
            logging.info("Local owner console ready. Open the private URL in %s", self.url_file)
            await asyncio.Future()
        finally:
            self.url_file.unlink(missing_ok=True)
            await runner.cleanup()
