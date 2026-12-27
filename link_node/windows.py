"""Windows ACLs, process trees, and UDP retry behavior."""

import ctypes
import secrets
import sys

import pywintypes
import win32api
import win32con
import win32file
import win32job
import win32security as security


def allow_late_udp_peer(sock):
    # An early NAT probe can trigger ICMP Port Unreachable. On Windows it may
    # stop the Proactor datagram reader before the other peer binds its port.
    # Apply SIO_UDP_CONNRESET = FALSE only to this connected retry socket.
    winsock = ctypes.windll.ws2_32
    sio_udp_connreset = 0x9800000C
    disabled, returned = ctypes.c_int(0), ctypes.c_ulong()
    result = winsock.WSAIoctl(
        ctypes.c_size_t(sock.fileno()),
        ctypes.c_ulong(sio_udp_connreset),
        ctypes.byref(disabled),
        ctypes.sizeof(disabled),
        None,
        0,
        ctypes.byref(returned),
        None,
        None,
    )
    if result != 0:
        raise ctypes.WinError(winsock.WSAGetLastError())


def current_sid():
    token = security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        user, _ = security.GetTokenInformation(token, security.TokenUser)
        return security.ConvertSidToStringSid(user)
    finally:
        token.Close()


def _private_dacl():
    descriptor = security.ConvertStringSecurityDescriptorToSecurityDescriptor(
        f"D:P(A;OICI;FA;;;{current_sid()})(A;OICI;FA;;;SY)", security.SDDL_REVISION_1
    )
    return descriptor.GetSecurityDescriptorDacl()


def _protect(path):
    # pathlib.mkdir cannot pass SECURITY_ATTRIBUTES. Replace the DACL
    # explicitly so Windows defaults cannot widen access to local data.
    protected = getattr(security, "PROTECTED_DACL_SECURITY_INFORMATION", 0x80000000)
    security.SetNamedSecurityInfo(
        str(path),
        security.SE_FILE_OBJECT,
        security.DACL_SECURITY_INFORMATION | protected,
        None,
        None,
        _private_dacl(),
        None,
    )


def create_home(home):
    # Supply a protected DACL to CreateDirectory, before writing any secrets.
    home.parent.mkdir(parents=True, exist_ok=True)
    sa = pywintypes.SECURITY_ATTRIBUTES()
    sa.SECURITY_DESCRIPTOR = security.ConvertStringSecurityDescriptorToSecurityDescriptor(
        f"D:P(A;OICI;FA;;;{current_sid()})(A;OICI;FA;;;SY)", security.SDDL_REVISION_1
    )
    try:
        win32file.CreateDirectory(str(home), sa)
    except pywintypes.error as exc:
        if exc.winerror == 183:
            raise FileExistsError(home) from exc
        raise OSError(f"cannot create private node directory: {home}") from exc
    require_private(home)


def private_directory(path):
    """Create or repair a private directory used for local node data."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        sa = pywintypes.SECURITY_ATTRIBUTES()
        sa.SECURITY_DESCRIPTOR = security.ConvertStringSecurityDescriptorToSecurityDescriptor(
            f"D:P(A;OICI;FA;;;{current_sid()})(A;OICI;FA;;;SY)", security.SDDL_REVISION_1
        )
        try:
            win32file.CreateDirectory(str(path), sa)
        except pywintypes.error as exc:
            if exc.winerror != 183:
                raise OSError(f"cannot create private directory: {path}") from exc
    _protect(path)
    for child in path.iterdir():
        _protect(child)
    require_private(path)


def require_private(home):
    # Accept the user, LocalSystem and the local Administrators group. Fail closed
    # on missing ACLs and unfamiliar ACEs, including existing imported credentials.
    trusted = {current_sid(), "S-1-5-18", "S-1-5-32-544"}
    for path in (home, *home.iterdir()):
        try:
            sd = security.GetNamedSecurityInfo(
                str(path),
                security.SE_FILE_OBJECT,
                security.OWNER_SECURITY_INFORMATION | security.DACL_SECURITY_INFORMATION,
            )
        except pywintypes.error as exc:
            # A live node can remove a temporary profile during "console".
            if exc.winerror == 2 and path != home and not path.exists():
                continue
            raise PermissionError(f"cannot verify Windows permissions on {path}") from exc
        acl = sd.GetSecurityDescriptorDacl()
        owner = security.ConvertSidToStringSid(sd.GetSecurityDescriptorOwner())
        if owner not in trusted or acl is None:
            raise PermissionError(f"private Windows owner and DACL required: {path}")
        for index in range(acl.GetAceCount()):
            ace = acl.GetAce(index)
            if ace[0][0] == security.ACCESS_DENIED_ACE_TYPE:
                continue
            if (
                ace[0][0] != security.ACCESS_ALLOWED_ACE_TYPE
                or security.ConvertSidToStringSid(ace[2]) not in trusted
            ):
                raise PermissionError(f"unsafe Windows access grant on {path}")


# A one-byte gate keeps the actual runner from creating children until the
# launcher is in the job. Read exactly one byte without buffering ACP input.
_GATE = """
import os, subprocess, sys
if os.read(0, 1) != b"1":
    sys.exit(1)
startupinfo = subprocess.STARTUPINFO()
startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
startupinfo.wShowWindow = subprocess.SW_HIDE
sys.exit(subprocess.call(
    sys.argv[1:], stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr,
    creationflags=subprocess.CREATE_NO_WINDOW, startupinfo=startupinfo,
))
"""


def gated_command(argv):
    # A venv's python.exe may start a second process before we assign the job.
    # Gate the real interpreter. The owner's runner still uses its original argv.
    python = getattr(sys, "_base_executable", None) or sys.executable
    return [python, "-I", "-S", "-c", _GATE, *argv]


def attach_job(proc):
    # pywin32 requires a string. Never reuse a job across concurrent turns.
    job = win32job.CreateJobObject(None, "link-node-" + secrets.token_hex(16))
    try:
        kind = win32job.JobObjectExtendedLimitInformation
        limits = win32job.QueryInformationJobObject(job, kind)
        limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, kind, limits)
        process = win32api.OpenProcess(
            win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, proc.pid
        )
        try:
            win32job.AssignProcessToJobObject(job, process)
        finally:
            process.Close()
        proc.stdin.write(b"1")
        return job
    except pywintypes.error as exc:
        job.Close()
        raise OSError("failed to secure runner process tree") from exc
    except BaseException:
        job.Close()
        raise
