"""Private HTTP client for an OpenCode background service.

OpenCode's CLI is useful as a compatibility fallback, but starting a fresh
process for every session read is expensive on Windows. The managed local
service publishes a loopback URL and a password in ``service.json``. This
module keeps that integration deliberately narrow. It accepts loopback HTTP
only and never forwards the password outside the local request.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import aiohttp


class OpenCodeServiceUnavailable(OSError):
    """The local service could not be reached or returned invalid JSON."""


class OpenCodeServiceAuthError(ValueError):
    """The local service rejected its credentials."""


class OpenCodeServiceHTTPError(ValueError):
    """The local service returned an HTTP error response."""


@dataclass(frozen=True)
class OpenCodeServiceEndpoint:
    base_url: str
    password: str


def _service_files():
    explicit = os.environ.get("OPENCODE_SERVICE_FILE")
    if explicit:
        yield Path(explicit).expanduser()

    state = os.environ.get("OPENCODE_STATE_HOME") or os.environ.get("XDG_STATE_HOME")
    if state:
        yield Path(state).expanduser() / "opencode" / "service.json"
    yield Path.home() / ".local" / "state" / "opencode" / "service.json"

    # Some Windows builds use the conventional local application-data tree.
    # Keep the documented XDG path first so an explicit OpenCode state path
    # always wins.
    if local_app_data := os.environ.get("LOCALAPPDATA"):
        yield Path(local_app_data) / "opencode" / "service.json"
        yield Path(local_app_data) / "opencode" / "state" / "service.json"


def _loopback_url(value):
    if not isinstance(value, str) or len(value) > 512:
        return None
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "http"
        or host not in {"127.0.0.1", "localhost", "::1"}
        or not port
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        return None
    return urlunsplit(("http", parsed.netloc, parsed.path.rstrip("/"), "", ""))


def discover_service():
    """Read a valid loopback endpoint without exposing its password."""
    seen = set()
    for path in _service_files():
        path = path.resolve()
        if path in seen:
            continue
        seen.add(path)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        base_url = _loopback_url(payload.get("url"))
        password = payload.get("password")
        if base_url and isinstance(password, str) and password:
            return OpenCodeServiceEndpoint(base_url, password)
    return None


class OpenCodeService:
    """A short-lived, loopback-only HTTP client for OpenCode's local API."""

    def __init__(self, endpoint: OpenCodeServiceEndpoint):
        self.endpoint = endpoint
        credentials = base64.b64encode(
            f"opencode:{endpoint.password}".encode("utf-8")
        ).decode("ascii")
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=4),
            trust_env=False,
            # Some Python installations have an incompatible Brotli extension
            # and cannot decode the compressed response emitted by OpenCode.
            # These local metadata responses are small, so explicitly request
            # identity encoding instead of making compression a dependency.
            headers={
                "Accept": "application/json",
                "Accept-Encoding": "identity",
                "Authorization": "Basic " + credentials,
            },
        )

    def _url(self, path):
        if not isinstance(path, str) or not path.startswith("/"):
            raise ValueError("invalid OpenCode API path")
        return self.endpoint.base_url + path

    async def request(self, method, path, data=None):
        try:
            async with self.session.request(
                method,
                self._url(path),
                json=data if data is not None else None,
            ) as response:
                if response.status in (401, 403):
                    raise OpenCodeServiceAuthError("OpenCode service authentication failed")
                if response.status >= 400:
                    raise OpenCodeServiceHTTPError(
                        f"OpenCode service returned HTTP {response.status}"
                    )
                raw = await response.read()
        except (OpenCodeServiceAuthError, OpenCodeServiceHTTPError):
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as error:
            raise OpenCodeServiceUnavailable("OpenCode service unavailable") from error
        try:
            return json.loads(raw) if raw.strip() else None
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise OpenCodeServiceUnavailable("OpenCode service returned invalid JSON") from error

    async def close(self):
        if not self.session.closed:
            await self.session.close()
