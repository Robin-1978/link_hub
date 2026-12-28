"""Small outbound A2A client used at the Node integration boundary.

The client deliberately owns no Link identity, task policy, or model session.
Callers provide an already authorized endpoint and decide which local Agent is
allowed to use it.  Link Node remains the source of truth for local work.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
from pathlib import Path
from typing import AsyncIterator
from urllib.parse import urlsplit, urlunsplit

import aiohttp

from .a2a import A2AMessage


MAX_ARTIFACT_SIZE = 32 * 1024 * 1024
RPC_VERSION = "2.0"


class A2AClientError(RuntimeError):
    """A remote A2A endpoint returned an error or an invalid response."""

    def __init__(self, message, *, code=None, data=None, status=None):
        super().__init__(message)
        self.code = code
        self.data = data
        self.status = status


def _endpoint(value: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("A2A endpoint is required")
    parsed = urlsplit(value)
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("invalid A2A endpoint port") from None
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or port is not None
        and not 1 <= port <= 65535
    ):
        raise ValueError("A2A endpoint must be an HTTP(S) URL without credentials or query")
    return value.rstrip("/")


def _same_origin(left: str, right: str) -> bool:
    a, b = urlsplit(left), urlsplit(right)
    return (a.scheme, a.hostname, a.port or (443 if a.scheme == "https" else 80)) == (
        b.scheme,
        b.hostname,
        b.port or (443 if b.scheme == "https" else 80),
    )


class A2AClient:
    """Authenticated client for one remote A2A Agent endpoint.

    ``message/send`` and task operations have bounded control-plane timeouts.
    ``message/stream`` has no total timeout because the remote Agent may run a
    long operation.  The caller can stop consuming the iterator to close it.
    """

    def __init__(self, endpoint: str, token: str | None = None, *, timeout=30, session=None):
        self.endpoint = _endpoint(endpoint)
        if token is not None and (not isinstance(token, str) or not token.isascii()):
            raise ValueError("invalid A2A bearer token")
        if type(timeout) is not int or not 1 <= timeout <= 300:
            raise ValueError("A2A timeout must be between 1 and 300 seconds")
        self.token = token
        self.timeout = timeout
        self._session = session
        self._owned = session is None

    def _headers(self):
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        return headers

    async def _session_for_request(self):
        if self._session is None:
            self._session = aiohttp.ClientSession(
                headers=self._headers(),
                raise_for_status=False,
            )
        return self._session

    async def close(self):
        if self._owned and self._session is not None:
            await self._session.close()
            self._session = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.close()

    async def _json_response(self, response):
        try:
            payload = await response.json(loads=json.loads)
        except (aiohttp.ContentTypeError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise A2AClientError(
                "A2A endpoint returned non-JSON data", status=response.status
            ) from exc
        if response.status < 200 or response.status >= 300:
            detail = payload.get("error") if isinstance(payload, dict) else None
            message = detail.get("message") if isinstance(detail, dict) else None
            raise A2AClientError(message or "A2A HTTP request failed", status=response.status, data=payload)
        if not isinstance(payload, dict):
            raise A2AClientError("A2A response must be an object", status=response.status)
        if "error" in payload:
            detail = payload["error"]
            if not isinstance(detail, dict):
                raise A2AClientError("A2A returned an invalid error")
            raise A2AClientError(
                detail.get("message", "A2A request failed"),
                code=detail.get("code"),
                data=detail.get("data"),
                status=response.status,
            )
        if "result" not in payload:
            raise A2AClientError("A2A response has no result", status=response.status)
        return payload["result"]

    async def _rpc(self, method: str, params: dict, *, timeout=None):
        if not isinstance(method, str) or not method:
            raise ValueError("invalid A2A method")
        if not isinstance(params, dict):
            raise ValueError("A2A params must be an object")
        session = await self._session_for_request()
        request_timeout = aiohttp.ClientTimeout(
            total=self.timeout if timeout is None else timeout,
            sock_connect=min(10, self.timeout),
            sock_read=self.timeout if timeout is None else timeout,
        )
        packet = {
            "jsonrpc": RPC_VERSION,
            "id": "a2a-" + secrets.token_hex(12),
            "method": method,
            "params": params,
        }
        try:
            async with session.post(
                self.endpoint,
                json=packet,
                timeout=request_timeout,
                headers=self._headers(),
            ) as response:
                return await self._json_response(response)
        except asyncio.TimeoutError as exc:
            raise A2AClientError("A2A control request timed out") from exc
        except aiohttp.ClientError as exc:
            raise A2AClientError("A2A connection failed") from exc

    async def agent_card(self) -> dict:
        """Fetch the endpoint's public Agent Card."""

        session = await self._session_for_request()
        url = self.endpoint + "/.well-known/agent-card.json"
        try:
            async with session.get(
                url,
                timeout=aiohttp.ClientTimeout(total=self.timeout, sock_connect=min(10, self.timeout)),
                headers={"Accept": "application/json"},
            ) as response:
                payload = await response.json(loads=json.loads)
                if response.status < 200 or response.status >= 300:
                    raise A2AClientError("Agent Card request failed", status=response.status, data=payload)
                if not isinstance(payload, dict):
                    raise A2AClientError("Agent Card must be an object", status=response.status)
                return payload
        except asyncio.TimeoutError as exc:
            raise A2AClientError("Agent Card request timed out") from exc
        except (aiohttp.ClientError, aiohttp.ContentTypeError, json.JSONDecodeError) as exc:
            raise A2AClientError("Agent Card request failed") from exc

    @staticmethod
    def message(
        text: str,
        *,
        message_id: str | None = None,
        context_id: str | None = None,
        task_id: str | None = None,
        metadata: dict | None = None,
    ) -> dict:
        if not isinstance(text, str) or not text.strip() or len(text) > 8192:
            raise ValueError("A2A text must contain 1 to 8192 characters")
        message = A2AMessage(
            messageId=message_id or "msg-" + secrets.token_hex(16),
            role="user",
            parts=[{"kind": "text", "text": text}],
            contextId=context_id,
            taskId=task_id,
            metadata=metadata,
        )
        return message.model_dump(exclude_none=True)

    async def send(self, message: dict, *, metadata: dict | None = None) -> dict:
        """Send one A2A Message and return its Task result."""

        if not isinstance(message, dict):
            raise ValueError("A2A message must be an object")
        params = {"message": message}
        if metadata is not None:
            params["metadata"] = metadata
        result = await self._rpc("message/send", params)
        if not isinstance(result, dict) or not isinstance(result.get("task"), dict):
            raise A2AClientError("A2A message/send returned no task", data=result)
        return result["task"]

    async def send_text(self, text: str, **kwargs) -> dict:
        return await self.send(self.message(text, **kwargs))

    async def get_task(self, task_id: str) -> dict:
        if not isinstance(task_id, str) or not task_id:
            raise ValueError("task id is required")
        result = await self._rpc("tasks/get", {"id": task_id})
        if not isinstance(result, dict) or not isinstance(result.get("task"), dict):
            raise A2AClientError("A2A tasks/get returned no task", data=result)
        return result["task"]

    async def cancel_task(self, task_id: str) -> dict:
        if not isinstance(task_id, str) or not task_id:
            raise ValueError("task id is required")
        result = await self._rpc("tasks/cancel", {"id": task_id})
        if not isinstance(result, dict) or not isinstance(result.get("task"), dict):
            raise A2AClientError("A2A tasks/cancel returned no task", data=result)
        return result["task"]

    async def stream(self, message: dict, *, metadata: dict | None = None) -> AsyncIterator[dict]:
        """Yield JSON objects from an A2A Server-Sent Events stream."""

        if not isinstance(message, dict):
            raise ValueError("A2A message must be an object")
        params = {"message": message}
        if metadata is not None:
            params["metadata"] = metadata
        packet = {
            "jsonrpc": RPC_VERSION,
            "id": "a2a-" + secrets.token_hex(12),
            "method": "message/stream",
            "params": params,
        }
        session = await self._session_for_request()
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=min(10, self.timeout), sock_read=None)
        try:
            async with session.post(
                self.endpoint,
                json=packet,
                timeout=timeout,
                headers={**self._headers(), "Accept": "text/event-stream"},
            ) as response:
                if response.status < 200 or response.status >= 300:
                    raise A2AClientError("A2A stream request failed", status=response.status)
                buffer = []
                async for line in response.content:
                    text = line.decode("utf-8").rstrip("\r\n")
                    if text == "":
                        if buffer:
                            data = "\n".join(buffer)
                            buffer = []
                            if data == "[DONE]":
                                return
                            try:
                                value = json.loads(data)
                            except json.JSONDecodeError as exc:
                                raise A2AClientError("invalid A2A SSE data") from exc
                            if isinstance(value, dict) and "error" in value:
                                detail = value["error"]
                                raise A2AClientError(
                                    detail.get("message", "A2A stream failed")
                                    if isinstance(detail, dict)
                                    else "A2A stream failed",
                                    code=detail.get("code") if isinstance(detail, dict) else None,
                                    data=detail.get("data") if isinstance(detail, dict) else None,
                                )
                            yield value
                        continue
                    if text.startswith("data:"):
                        buffer.append(text[5:].lstrip())
                if buffer:
                    try:
                        yield json.loads("\n".join(buffer))
                    except json.JSONDecodeError as exc:
                        raise A2AClientError("invalid A2A SSE data") from exc
        except asyncio.TimeoutError as exc:
            raise A2AClientError("A2A stream connection timed out") from exc
        except aiohttp.ClientError as exc:
            raise A2AClientError("A2A stream connection failed") from exc

    async def download_artifact(self, uri: str, destination: str | os.PathLike) -> Path:
        """Download a same-origin artifact with atomic replacement and a size cap."""

        if not isinstance(uri, str) or not _same_origin(self.endpoint, uri):
            raise ValueError("artifact URI must use the A2A endpoint origin")
        parsed = urlsplit(uri)
        if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password:
            raise ValueError("invalid artifact URI")
        target = Path(destination).expanduser()
        part = target.with_name(target.name + ".part")
        session = await self._session_for_request()
        digest = hashlib.sha256()
        size = 0
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            async with session.get(
                urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, "")),
                timeout=aiohttp.ClientTimeout(total=self.timeout, sock_connect=min(10, self.timeout)),
                headers={"Accept": "application/octet-stream", **({"Authorization": "Bearer " + self.token} if self.token else {})},
            ) as response:
                if response.status < 200 or response.status >= 300:
                    raise A2AClientError("artifact download failed", status=response.status)
                with part.open("wb") as handle:
                    async for chunk in response.content.iter_chunked(64 * 1024):
                        size += len(chunk)
                        if size > MAX_ARTIFACT_SIZE:
                            raise A2AClientError("artifact exceeds the size limit")
                        handle.write(chunk)
                        digest.update(chunk)
                    handle.flush()
                    os.fsync(handle.fileno())
            os.replace(part, target)
            return target
        except (asyncio.TimeoutError, aiohttp.ClientError) as exc:
            part.unlink(missing_ok=True)
            raise A2AClientError("artifact download failed") from exc
        except BaseException:
            part.unlink(missing_ok=True)
            raise
