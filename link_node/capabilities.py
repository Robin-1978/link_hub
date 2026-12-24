"""Small, read-only capabilities that are safe to expose through a chat turn.

The capability broker deliberately has no shell escape hatch.  Each capability
has a bounded result and is implemented by the Node itself, so an agent never
gets a second command channel by asking for a status check.
"""

import os
import platform
import shutil
import time
from pathlib import Path


def _memory() -> dict | None:
    """Return total and available memory where the host exposes it cheaply."""
    if os.name == "nt":
        try:
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [
                    ("length", ctypes.c_uint32),
                    ("memoryLoad", ctypes.c_uint32),
                    ("totalPhys", ctypes.c_uint64),
                    ("availPhys", ctypes.c_uint64),
                    ("totalPage", ctypes.c_uint64),
                    ("availPage", ctypes.c_uint64),
                    ("totalVirtual", ctypes.c_uint64),
                    ("availVirtual", ctypes.c_uint64),
                    ("availExtended", ctypes.c_uint64),
                ]

            status = Status()
            status.length = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return {
                    "totalBytes": status.totalPhys,
                    "availableBytes": status.availPhys,
                    "usedPercent": status.memoryLoad,
                }
        except (AttributeError, OSError, TypeError):
            return None
        return None

    try:
        values = {}
        for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
            key, value = line.split(":", 1)
            fields = value.strip().split()
            if fields and fields[0].isdigit():
                values[key] = int(fields[0]) * (
                    1024 if len(fields) > 1 and fields[1] == "kB" else 1
                )
        total = values.get("MemTotal")
        available = values.get("MemAvailable", values.get("MemFree"))
        if total is not None and available is not None:
            return {
                "totalBytes": total,
                "availableBytes": available,
                "usedPercent": round((total - available) * 100 / total, 1),
            }
    except (OSError, ValueError):
        pass
    return None


def _load() -> dict:
    try:
        values = os.getloadavg()
        return {
            "one": round(values[0], 2),
            "five": round(values[1], 2),
            "fifteen": round(values[2], 2),
        }
    except (AttributeError, OSError):
        return {}


def system_snapshot(home: Path) -> dict:
    """Return bounded host health data without paths, environment, or secrets."""
    usage = shutil.disk_usage(home)
    disk = {
        "totalBytes": usage.total,
        "freeBytes": usage.free,
        "usedPercent": round((usage.total - usage.free) * 100 / usage.total, 1)
        if usage.total
        else 0,
    }
    result = {
        "schema": "linkhub.system.v1",
        "capturedAt": int(time.time()),
        "platform": platform.system().lower(),
        "cpuCount": os.cpu_count() or 1,
        "load": _load(),
        "memory": _memory(),
        "disk": disk,
    }
    try:
        result["uptimeSeconds"] = int(float(Path("/proc/uptime").read_text().split()[0]))
    except (OSError, ValueError, IndexError):
        pass
    return result
