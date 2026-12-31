"""Platform-specific defaults for subprocesses owned by the Node."""

import asyncio
import contextlib
import os
import signal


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


@contextlib.asynccontextmanager
async def runner_process(argv, work, env=None):
    """Own exactly one hidden subprocess tree, including on cancellation."""
    job = None
    if os.name == "nt":
        from .windows import attach_job, gated_command

        argv = gated_command(argv)
    process_options = hidden_process_kwargs()
    proc = await asyncio.create_subprocess_exec(
        *argv,
        env=env,
        cwd=work,
        start_new_session=os.name != "nt",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=131072,
        **process_options,
    )
    try:
        if os.name == "nt":
            job = attach_job(proc)
        yield proc
    finally:
        if job is not None:
            job.Close()
        elif os.name == "nt":
            # Job setup failed before the launcher could start the runner.
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
        else:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
        await proc.wait()
