"""Manage one login task or one WinSW service without replacing the SCM image."""

import getpass
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from xml.etree import ElementTree as ET

NAMES = ("link-node", "LinkNode", "Link Node")
BUNDLE = Path(__file__).resolve().parent


def choose_mode(mode, services, tasks):
    if len(services) > 1 or len(tasks) > 1 or (services and tasks):
        raise RuntimeError("Multiple Link startup entries. Resolve the conflict first.")
    existing = "service" if services else "desktop" if tasks else None
    if existing and mode not in ("auto", existing):
        raise RuntimeError("Upgrade must preserve the installed mode")
    return existing or ("service" if mode == "service" else "desktop")


def identify(arguments):
    import win32api

    args = list(win32api.CommandLineToArgv("python.exe " + arguments)[1:])
    if args[-6:-3] != ["-m", "link_node", "serve"] or args[-2] != "--web":
        raise RuntimeError("Unknown startup command. No changes made.")
    if not Path(args[-3]).is_absolute() or not args[-1].isdigit():
        raise RuntimeError("Expected an absolute Node directory and console port")
    return Path(args[-3]), args[-1]


def check_user(account):
    import win32api
    import win32security as security

    from link_node.windows import current_sid

    if account.startswith(".\\"):
        account = win32api.GetComputerName() + account[1:]
    sid = (
        security.ConvertSidToStringSid(security.LookupAccountName(None, account)[0])
        if not account.startswith("S-1-")
        else account
    )
    if sid != current_sid() or sid in ("S-1-5-18", "S-1-5-19", "S-1-5-20"):
        raise RuntimeError("Use the same Windows user as the existing Node")


def wait_stopped(host):
    for _ in range(100):
        if not host.running():
            return
        time.sleep(0.4)
    raise RuntimeError("Could not stop the selected Node host")


class Desktop:
    mode = "desktop"

    def __init__(self, scheduler, folder, task):
        import win32api

        self.folder = folder
        self.task = task
        self.name = task.Name if task else NAMES[0]
        self.home, self.port = None, "8787"
        self.user = win32api.GetUserNameEx(win32api.NameSamCompatible)
        if task:
            self.original = task.Xml
            job = task.Definition
            if job.Actions.Count != 1 or job.Principal.LogonType != 3 or job.Principal.RunLevel:
                raise RuntimeError("Unexpected task identity or actions")
            check_user(job.Principal.UserId)
            self.home, self.port = identify(job.Actions.Item(1).Arguments)
        else:
            job = scheduler.NewTask(0)
            job.Principal.UserId = self.user
            job.Principal.LogonType = 3  # TASK_LOGON_INTERACTIVE_TOKEN
            job.Principal.RunLevel = 0
            job.Triggers.Create(9).UserId = self.user  # TASK_TRIGGER_LOGON
            job.Settings.DisallowStartIfOnBatteries = False
            job.Settings.StopIfGoingOnBatteries = False
            job.Settings.StartWhenAvailable = True
            job.Settings.ExecutionTimeLimit = "PT0S"
            job.Settings.RestartInterval = "PT1M"
            job.Settings.RestartCount = 3
            job.Actions.Create(0)
        self.job = job

    def running(self):
        return self.task is not None and self.folder.GetTask(self.name).State in (2, 4)

    def configure(self, python, args):
        action = self.job.Actions.Item(1)
        action.Path = str(python.with_name("pythonw.exe"))
        action.Arguments = args
        self.task = self.folder.RegisterTaskDefinition(
            self.name, self.job, 4 if self.home else 2, self.user, "", 3
        )

    def start(self):
        self.task.Run("")

    def stop(self):
        self.task.Stop(0)
        wait_stopped(self)

    def restore(self):
        if self.home:
            self.task = self.folder.RegisterTask(self.name, self.original, 4, self.user, "", 3)
        elif self.task is not None:
            self.folder.DeleteTask(self.name, 0)


def set_command(xml, python, arguments):
    """Preserve wrapper settings. The SCM alone owns the account and password."""
    xml.find("executable").text = str(python)
    xml.find("arguments").text = arguments
    account = xml.find("serviceaccount")
    if account is not None:
        xml.remove(account)
    return ET.tostring(xml, encoding="utf-8", xml_declaration=True)


class Service:
    mode = "service"

    def __init__(self, root, manager, name):
        import win32api
        import win32service as scm
        from win32com.shell import shell

        if not shell.IsUserAnAdmin():
            raise RuntimeError("Open an elevated terminal as the Node owner for service mode")
        self.manager = manager
        self.service = None
        self.home, self.port = None, "8787"
        self.added_right = False
        self.user = win32api.GetUserNameEx(win32api.NameSamCompatible)
        check_user(self.user)
        if name:
            self.service = scm.OpenService(
                manager,
                name,
                scm.SERVICE_QUERY_CONFIG
                | scm.SERVICE_QUERY_STATUS
                | scm.SERVICE_START
                | scm.SERVICE_STOP,
            )
            config = scm.QueryServiceConfig(self.service)
            check_user(config[7])
            if config[1] == scm.SERVICE_DISABLED:
                raise RuntimeError("The service is disabled. Check its status before upgrading.")
            command = win32api.CommandLineToArgv(config[3])
            if len(command) != 1 or not Path(command[0]).is_absolute():
                raise RuntimeError("Expected a standalone WinSW service image")
            self.path = Path(command[0]).with_suffix(".xml")
            self.original = self.path.read_bytes()
            self.xml = ET.fromstring(self.original)
            if (
                self.xml.tag != "service"
                or self.xml.findtext("id") != name
                or not self.xml.findtext("executable")
            ):
                raise RuntimeError("Unrecognized service wrapper")
            self.home, self.port = identify(self.xml.findtext("arguments", ""))
        else:
            self.path = root / "service" / "link-node.xml"
            if self.path.exists() or self.path.with_suffix(".exe").exists():
                raise RuntimeError("Service files already exist. Check the previous installation.")
            self.xml = ET.fromstring("""<service>
              <id>link-node</id><name>Link Node</name>
              <executable/><arguments/><stoptimeout>30 sec</stoptimeout>
              <log mode="roll-by-size"><sizeThreshold>10240</sizeThreshold><keepFiles>5</keepFiles></log>
            </service>""")
            for key in ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "PATH"):
                ET.SubElement(self.xml, "env", name=key, value=os.environ[key])
            ET.SubElement(self.xml, "env", name="HOME", value=str(Path.home()))

    def running(self):
        import win32service as scm

        return (
            self.service is not None
            and scm.QueryServiceStatus(self.service)[1] != scm.SERVICE_STOPPED
        )

    def configure(self, python, args):
        import win32service as scm

        from link_node.local import save

        data = set_command(self.xml, python, args)
        if self.home:
            save(self.path, data)
            return
        if not sys.stdin.isatty():
            raise RuntimeError("Install a service from the owner's interactive terminal")
        password = getpass.getpass("Windows password for the current Node owner (not a PIN): ")
        if not password:
            raise RuntimeError("Service installation canceled")
        self.path.parent.mkdir(exist_ok=True)
        save(self.path, data)
        wrapper = self.path.with_suffix(".exe")
        shutil.copyfile(BUNDLE / "WinSW-x64.exe", wrapper)
        try:
            self.service = scm.CreateService(
                self.manager,
                NAMES[0],
                "Link Node",
                scm.SERVICE_ALL_ACCESS,
                scm.SERVICE_WIN32_OWN_PROCESS,
                scm.SERVICE_AUTO_START,
                scm.SERVICE_ERROR_NORMAL,
                f'"{wrapper}"',
                None,
                False,
                ["Tcpip"],
                self.user,
                password,
            )
        finally:
            del password
        self.logon_right(True)
        scm.ChangeServiceConfig2(self.service, scm.SERVICE_CONFIG_DELAYED_AUTO_START_INFO, True)
        scm.ChangeServiceConfig2(
            self.service,
            scm.SERVICE_CONFIG_FAILURE_ACTIONS,
            {
                "ResetPeriod": 3600,
                "RebootMsg": None,
                "Command": None,
                "Actions": [(scm.SC_ACTION_RESTART, 5000)],
            },
        )

    def logon_right(self, grant):
        import win32security as security

        sid = security.LookupAccountName(None, self.user)[0]
        policy = security.LsaOpenPolicy(
            None, security.POLICY_LOOKUP_NAMES | security.POLICY_CREATE_ACCOUNT
        )
        try:
            rights = ("SeServiceLogonRight",)
            if not grant:
                security.LsaRemoveAccountRights(policy, sid, False, rights)
                return
            try:
                if rights[0] in security.LsaEnumerateAccountRights(policy, sid):
                    return
            except security.error as exc:
                if exc.winerror != 2:
                    raise
            security.LsaAddAccountRights(policy, sid, rights)
            self.added_right = True
        finally:
            security.LsaClose(policy)

    def start(self):
        import win32service as scm

        scm.StartService(self.service, None)

    def stop(self):
        import win32service as scm

        scm.ControlService(self.service, scm.SERVICE_CONTROL_STOP)
        wait_stopped(self)

    def restore(self):
        import win32service as scm

        from link_node.local import save

        if self.home:
            save(self.path, self.original)
            return
        if self.service:
            scm.DeleteService(self.service)
            scm.CloseServiceHandle(self.service)
            self.service = None
        if self.added_right:
            self.logon_right(False)
        self.path.unlink(missing_ok=True)
        self.path.with_suffix(".exe").unlink(missing_ok=True)


def discover(root, mode):
    import win32com.client
    import win32service as scm

    scheduler = win32com.client.Dispatch("Schedule.Service")
    scheduler.Connect()
    folder = scheduler.GetFolder("\\")
    tasks = [
        task
        for task in folder.GetTasks(1)
        if task.Name.lower() in ("link-node", "linknode", "link node")
    ]
    manager = scm.OpenSCManager(
        None, None, scm.SC_MANAGER_CONNECT | scm.SC_MANAGER_ENUMERATE_SERVICE
    )
    services = [
        s[0]
        for s in scm.EnumServicesStatus(manager)
        if s[0].lower() in ("link-node", "linknode", "link node")
    ]
    mode = choose_mode(mode, services, [t for t in tasks if t.Enabled])
    if mode == "service":
        if not services and tasks:
            raise RuntimeError("A disabled Node task exists. Check ownership before installing.")
        if not services:
            manager = scm.OpenSCManager(None, None, scm.SC_MANAGER_CREATE_SERVICE)
        return Service(root, manager, services[0] if services else None)
    if tasks and not any(t.Enabled for t in tasks):
        raise RuntimeError("The existing Node task is disabled. Check its status before upgrading.")
    return Desktop(scheduler, folder, next((t for t in tasks if t.Enabled), None))


def switch(target, root, home, python, ready):
    args = subprocess.list2cmdline(
        ["-I", "-X", "utf8", "-u", "-m", "link_node", "serve", str(home), "--web", target.port]
    )
    active = target.running()
    if active:
        target.stop()
    try:
        target.configure(python, args)
        target.start()
        ready()
    except BaseException:
        if target.running():
            target.stop()
        target.restore()
        if active:
            target.start()
        raise
