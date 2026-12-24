"""Temporary homes for the subprocess demos."""

from contextlib import contextmanager
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp
from time import sleep


@contextmanager
def demo_workspace():
    root = Path(mkdtemp(prefix="link-demo-"))
    try:
        yield root
    finally:
        # A Windows venv launcher can exit before its child releases SQLite's
        # shared memory file. Retry only a sharing violation, for at most 2s.
        for attempt in range(41):
            try:
                rmtree(root)
                break
            except PermissionError as exc:
                if getattr(exc, "winerror", None) != 32 or attempt == 40:
                    raise
                sleep(0.05)
