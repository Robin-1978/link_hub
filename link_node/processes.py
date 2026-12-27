"""Platform-specific defaults for subprocesses owned by the Node."""

import os


def hidden_process_kwargs():
    """Return options that keep Windows child consoles invisible.

    ACP and native CLI processes communicate through redirected stdio. They do
    not need an interactive console, so a Windows Node must not create a new
    console window for every turn or project query. Returning an empty mapping
    keeps the POSIX process path unchanged.
    """
    if os.name != "nt":
        return {}
    import subprocess

    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = subprocess.SW_HIDE
    return {
        "creationflags": subprocess.CREATE_NO_WINDOW,
        "startupinfo": startupinfo,
    }
