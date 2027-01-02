"""MCP stdio bridge. Identity is bound by a private profile, never by model input."""

import argparse
import asyncio
import base64
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import ssl
from pathlib import Path
from typing import Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

USE_LOOPBACK = os.name == "nt"
MAX_ATTACHMENT_SIZE = 32 * 1024 * 1024
ATTACHMENT_CHUNK = 48 * 1024

if __package__:
    from . import cli
    from .adapters import CLIENTS, client_config
    from .agent_contract import instructions
else:  # Source checkout launched as a standalone stdio script.
    import cli
    from adapters import CLIENTS, client_config
    from agent_contract import instructions


def task_tools(server, call, upload_files, download_attachment):
    """The host binds conversation, expiry and recipients. No task management tools."""

    @server.tool()
    async def send(
        to: str,
        text: str,
        work: dict[str, Any] | None = None,
        responsePolicy: Literal["required", "optional", "none"] = "required",
        replyTo: str | None = None,
        files: list[str] | None = None,
    ) -> dict[str, Any]:
        """Use one channel for a peer message or delegated work.
        Set work to {capability, ttl} when the peer must execute and report a result.
        Omit work for conversation. The node returns a durable event handle immediately."""
        attachments = await upload_files(files)
        return await call(
            "send",
            to=to,
            text=text,
            work=work,
            responsePolicy=responsePolicy,
            replyTo=replyTo,
            attachments=attachments,
        )

    @server.tool()
    async def read_evidence(cursor: int = 0) -> dict[str, Any]:
        """Fetch evidence and proposals from the requester for this case, only when needed."""
        return await call("read_evidence", cursor=cursor)

    @server.tool()
    async def read_inbox(cursor: int = 0) -> dict[str, Any]:
        """Read direct replies to this turn's messages and this task's approved subtasks."""
        return await call("read_inbox", cursor=cursor)

    @server.tool()
    async def download_file(attachment_id: str, path: str) -> dict[str, Any]:
        """Download an attachment from this conversation to a local path and verify its hash."""
        return await download_attachment(attachment_id, path)


async def open_local(path: Path):
    limit = 8 * 1024 * 1024
    if not USE_LOOPBACK:
        return await asyncio.open_unix_connection(str(path), limit=limit)

    # Resolve each call afresh. Never send a bearer token to an unverified
    # listener that reused a previous node's loopback port.
    endpoint = json.loads(path.read_bytes())
    node, port = endpoint["node"], endpoint["port"]
    if not isinstance(node, str) or type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("invalid local node endpoint")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_verify_locations(cafile=path.with_name(f"{node}.crt"))
    return await asyncio.open_connection(
        "127.0.0.1", port, ssl=ctx, server_hostname=node, ssl_handshake_timeout=5, limit=limit
    )


def build_server(profile: dict, path: Path, *, owner=False) -> MCPServer:
    server = MCPServer(
        "link_mcp",
        version="0.12.0",
        instructions=instructions(profile, path),
    )

    async def call(method, **params):
        try:
            reader, writer = await asyncio.wait_for(open_local(Path(profile["socket"])), 10)
        except (OSError, asyncio.TimeoutError) as exc:
            raise cli.LinkError("unavailable", "cannot connect to the local Node") from exc
        try:
            request = {"token": profile["token"], "method": method, "params": params}
            writer.write(json.dumps(request, ensure_ascii=False).encode() + b"\n")
            await writer.drain()
            budget = params["timeout"] + 5 if method == "wait_reply" else 15
            response = json.loads(await asyncio.wait_for(reader.readline(), budget))
            if "error" in response:
                raise cli.LinkError(response.get("code", "rejected"), response["error"])
            result = response["result"]
            # Avoid sending the redundant display projection to the model.
            for event in result.get("events", []):
                event.pop("work", None)
            return result
        finally:
            writer.close()

    async def upload_files(files: list[str] | None, request_id=None) -> list[dict[str, Any]]:
        if not files:
            return []
        if not isinstance(files, list) or len(files) > 8:
            raise ValueError("files must contain at most 8 paths")
        attachments = []
        for index, value in enumerate(files):
            path = Path(value).expanduser()
            if not path.is_file():
                raise ValueError(f"file not found: {path}")
            size = path.stat().st_size
            if not 1 <= size <= MAX_ATTACHMENT_SIZE:
                raise ValueError("file size must be between 1 byte and 32 MiB")
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                while chunk := handle.read(ATTACHMENT_CHUNK):
                    digest.update(chunk)
            metadata = {
                # Retries use the same upload slot for this identity, request and position.
                "id": hmac.digest(
                    profile["token"].encode(), json.dumps([request_id, index]).encode(), "sha256"
                ).hex()[:32]
                if request_id
                else secrets.token_hex(16),
                "name": path.name,
                "mime": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                "size": size,
                "sha256": digest.hexdigest(),
            }
            offset = 0
            with path.open("rb") as handle:
                while True:
                    chunk = handle.read(ATTACHMENT_CHUNK)
                    if not chunk:
                        break
                    result = await call(
                        "upload_attachment",
                        **metadata,
                        offset=offset,
                        data=base64.b64encode(chunk).decode("ascii"),
                        complete=offset + len(chunk) == size,
                    )
                    next_offset = result.get("nextOffset")
                    if result.get("complete") and next_offset == size:
                        break
                    if next_offset != offset + len(chunk):
                        raise ValueError("attachment upload offset mismatch")
                    offset = next_offset
            attachments.append(metadata)
        return attachments

    async def download_attachment(attachment_id: str, path: str) -> dict[str, Any]:
        if not isinstance(attachment_id, str) or not attachment_id:
            raise ValueError("invalid attachment id")
        destination = Path(path).expanduser()
        part = destination.with_name(destination.name + ".part")
        destination.parent.mkdir(parents=True, exist_ok=True)
        offset = 0
        digest = hashlib.sha256()
        metadata = None
        try:
            with part.open("wb") as handle:
                while True:
                    chunk = await call(
                        "download_attachment",
                        id=attachment_id,
                        offset=offset,
                        limit=ATTACHMENT_CHUNK,
                    )
                    current = chunk.get("attachment")
                    data = base64.b64decode(chunk.get("data", ""), validate=True)
                    if metadata is None:
                        metadata = current
                    if current != metadata or chunk.get("offset") != offset:
                        raise ValueError("attachment metadata or offset changed")
                    handle.write(data)
                    digest.update(data)
                    next_offset = chunk.get("nextOffset")
                    if next_offset != offset + len(data):
                        raise ValueError("attachment download offset mismatch")
                    offset = next_offset
                    if chunk.get("complete"):
                        break
                handle.flush()
                os.fsync(handle.fileno())
            if (
                not metadata
                or offset != metadata["size"]
                or digest.hexdigest() != metadata["sha256"]
            ):
                raise ValueError("attachment SHA-256 or size does not match")
            os.replace(part, destination)
            return {"path": str(destination), "attachment": metadata}
        except BaseException:
            part.unlink(missing_ok=True)
            raise

    if profile.get("scope") == "chat":
        return server

    @server.tool()
    async def list_peers() -> dict[str, Any]:
        """Paired Agents can directly request work={}. allowedIncomingTasks lists
        explicit incoming capabilities, not a requirement for direct work."""
        return await call("list_peers")

    @server.tool()
    async def wait_reply(eventId: str, timeout: int = 30) -> dict[str, Any]:
        """Wait 0–60 seconds for this direct send's answer, question or outcome.
        Zero checks now. A timeout leaves the work running. Follow questions
        with send(replyTo=reply.eventId), then wait on the original eventId."""
        if not 0 <= timeout <= 60:
            raise ToolError("timeout must be between 0 and 60 seconds")
        return await call("wait_reply", eventId=eventId, timeout=timeout)

    if profile.get("scope") == "task":
        task_tools(server, call, upload_files, download_attachment)
        return server

    def client_session(ctx: Context) -> str:
        # Per-call metadata, never the shared MCP process id, working directory
        # or an argument chosen by the model. Only the local Node sees the digest.
        try:
            meta = ctx.request_context.meta or {}
        except ValueError:
            return ""  # One-shot CLI calls have no host session.
        for key in ("ai.opencode/sessionID", "threadId"):
            value = meta.get(key)
            if isinstance(value, str) and value.strip():
                return hashlib.sha256(f"{key}\0{value}".encode()).hexdigest()
        return ""

    @server.tool()
    async def list_threads(
        peer: str, limit: int = 25, before: int | None = None, native: bool = False
    ) -> dict[str, Any]:
        """List threads, newest first. Page with nextBefore. Native IDE selection is owner-only."""
        if native and not owner:
            raise ToolError("native session selection requires the local owner")
        return await call(
            "list_threads",
            peer=peer,
            limit=limit,
            before=before,
            **({"native": True} if native else {}),
        )

    @server.tool()
    async def send(
        ctx: Context,
        to: str,
        text: str,
        threadId: str | None = None,
        caseId: str | None = None,
        replyTo: str | None = None,
        work: dict[str, Any] | None = None,
        responsePolicy: Literal["required", "optional", "none"] = "required",
        clientRequestId: str | None = None,
        newThread: bool = False,
        files: list[str] | None = None,
    ) -> dict[str, Any]:
        """Send asynchronously. Omit work to talk. work={} requests tracked execution.
        required requests a reply, optional permits silence, none only notifies.
        Continue this IDE session's topic or set threadId. newThread starts over.
        replyTo answers an event. files are local paths. Wait on the returned eventId."""
        if clientRequestId is None:
            clientRequestId = secrets.token_hex(16)
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}", clientRequestId):
            raise ToolError("invalid clientRequestId")
        params = {
            "to": to,
            "text": text,
            "work": work,
            "threadId": threadId,
            "clientRequestId": clientRequestId,
            "newThread": newThread,
        }
        if owner:
            if (
                work is None
                or files
                or caseId is not None
                or replyTo is not None
                or responsePolicy != "required"
            ):
                raise ToolError("owner sends require a local text work request")
        else:
            params.update(
                clientSession=client_session(ctx),
                caseId=caseId,
                replyTo=replyTo,
                responsePolicy=responsePolicy,
                attachments=await upload_files(files, clientRequestId),
            )
        receipt = await call("send", **params)
        return dict(receipt, clientRequestId=clientRequestId)

    if owner:
        return server

    @server.tool()
    async def peer_status(peer: str) -> dict[str, Any]:
        """Check a connected Node and its Agent's overall activity, not a particular send."""
        return await call("peer_status", peer=peer)

    @server.tool()
    async def read_inbox(
        ctx: Context,
        cursor: int | None = None,
        limit: int = 25,
        threadId: str | None = None,
        caseId: str | None = None,
        peer: str | None = None,
    ) -> dict[str, Any]:
        """New incoming events for this IDE session. cursor=0 replays from the start.
        Filters include both directions. Page manual reads with nextCursor while more.
        Merge changes by eventId and peer. Check autoCursor for session tracking."""
        return await call(
            "read_inbox",
            cursor=cursor,
            limit=limit,
            threadId=threadId,
            caseId=caseId,
            peer=peer,
            clientSession=client_session(ctx),
        )

    @server.tool()
    async def download_file(attachment_id: str, path: str) -> dict[str, Any]:
        """Download an attachment from this conversation to a local path and verify its hash."""
        return await download_attachment(attachment_id, path)

    return server


def main():
    parser = argparse.ArgumentParser(
        description="Link MCP",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=cli.HELP,
    )
    parser.add_argument("profile", type=Path, metavar="PROFILE_OR_HOME")
    parser.add_argument("tool", nargs="?", help="tool name or tools to list the available schemas")
    parser.add_argument("arguments", nargs="?", default="{}", help="JSON arguments or - for stdin")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--config", choices=CLIENTS, help="print a client config snippet")
    mode.add_argument("--owner", action="store_true", help="run a local owner command once")
    args = parser.parse_args()
    path = args.profile.expanduser().resolve()
    if args.config:
        if args.tool or not path.is_file():
            parser.error("--config requires only a local Agent profile")
        print(client_config(args.config, path))
        return
    if args.owner and not args.tool:
        parser.error("--owner requires a one-shot tool")
    try:
        if args.owner:
            from link_node.local import require_private

            require_private(path)
            profile = {
                "socket": str(path / "node.sock"),
                "scope": "owner",
                "token": (path / "owner.key").read_text().strip(),
            }
        else:
            profile = json.loads(path.read_bytes())
            if not isinstance(profile, dict) or not all(
                isinstance(profile.get(k), str) and profile[k] for k in ("token", "socket")
            ):
                raise ValueError()
    except (OSError, ValueError, ImportError):
        cli.fail(
            "unavailable", "check the profile or private Node installation and running service"
        )
    server = build_server(profile, path, owner=args.owner)
    if args.tool:
        try:
            print(json.dumps(asyncio.run(cli.invoke(server, args.tool, args.arguments))))
        except KeyboardInterrupt:
            raise SystemExit(130) from None
    else:
        server.run(transport="stdio")


if __name__ == "__main__":
    main()
