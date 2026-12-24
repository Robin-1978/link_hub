"""Optional real Dart device against ephemeral Python WSS and mTLS endpoints."""

import asyncio
import json
import shutil
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec

import test_devices as client

site = client.site
APP = Path(__file__).resolve().parents[1] / "link_app"


@pytest.mark.skipif(
    not shutil.which("dart") or not (APP / ".dart_tool/package_config.json").exists(),
    reason="needs Dart on PATH and flutter pub get in link_app",
)
async def test_dart_device_binding_and_reconnect(site):
    async with client.running(site) as (node, owner):
        await client.post(owner, "local", name="robin", other="bot")
        await client.post(owner, "contact", name="bot", address="east/robin", allowed=["review"])
        invitation = await client.post(owner, "device-invite", name="robin", writable=True)
        proc = await asyncio.create_subprocess_exec(
            "dart",
            "--packages=.dart_tool/package_config.json",
            "tool/device_smoke.dart",
            str(site[1] / "localhost/localhost.crt"),
            cwd=APP,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        try:
            proc.stdin.write(invitation["invitation"].encode() + b"\n")
            await proc.stdin.drain()
            pin = (await asyncio.wait_for(proc.stdout.readline(), 75)).decode().strip()
            assert pin
            await client.wait(
                lambda: node.devices.pending["status"] == "confirm" or proc.returncode is not None,
                timeout=18,
            )
            assert node.devices.pending.get("fingerprint") == pin
            await client.post(owner, "device-decision", id=invitation["id"], action="approve")
            output, _ = await asyncio.wait_for(proc.communicate(), 35)
            assert proc.returncode == 0
            cert = x509.load_der_x509_certificate(
                node.store.db.execute("SELECT certificate FROM devices").fetchone()[0]
            )
            cert.verify_directly_issued_by(cert)
            assert isinstance(cert.public_key().curve, ec.SECP256R1)
            assert cert.signature_hash_algorithm.name == "sha256"
            assert json.loads(output) == ["message", "request_task"]
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
