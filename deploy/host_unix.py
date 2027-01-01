"""Use one per-user release symlink with the native systemd or launchd job."""

import os
import plistlib
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

LABEL = "dev.linkhub.node"
UNIT = "link-node.service"


def run(*command, check=True):
    return subprocess.run(command, check=check, text=True, capture_output=True)


def link(path, destination):
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / "link"
        tmp.symlink_to(destination, target_is_directory=True)
        os.replace(tmp, path)


def service_home(arguments, current):
    program = Path(arguments[0])
    if program.parent != current / "bin" or program.name not in ("python", "link_node"):
        raise RuntimeError("Existing job does not use the Link release directory")
    return Path(arguments[arguments.index("serve") + 1])


class Systemd:
    def __init__(self, root, mode):
        self.unit = Path.home() / ".config/systemd/user" / UNIT
        self.home = None
        self.cmd = ["systemctl", "--user"]
        run(*self.cmd, "show-environment")
        if self.unit.exists():
            line = next(s for s in self.unit.read_text().splitlines() if s.startswith("ExecStart="))
            words = shlex.split(line.removeprefix("ExecStart="))
            words = [
                s.replace("%h/", str(Path.home()) + "/").replace("%%", "%").replace("$$", "$")
                for s in words
            ]
            self.home = service_home(words, root / "current")
        elif run(*self.cmd, "cat", UNIT, check=False).returncode == 0:
            raise RuntimeError("A different Link systemd unit already exists")
        self.linger = ["loginctl", "show-user", str(os.getuid()), "-p", "Linger", "--value"]
        enabled = run(*self.linger, check=False).stdout.strip() == "yes"
        self.mode = "service" if enabled or mode == "service" else "desktop"
        self.enable_linger = mode == "service" and not enabled

    def running(self):
        return run(*self.cmd, "is-active", "--quiet", UNIT, check=False).returncode == 0

    def install(self, home):
        self.unit.parent.mkdir(parents=True, exist_ok=True)
        data = Path(__file__).with_name(UNIT).read_text()
        directory = str(home).replace("\\", "\\\\").replace('"', '\\"')
        directory = directory.replace("%", "%%").replace("$", "$$")
        with self.unit.open("x") as f:
            f.write(data.replace("%h/.link/node", '"' + directory + '"'))

    def start(self):
        run(*self.cmd, "daemon-reload")
        if not self.home:
            run(*self.cmd, "enable", UNIT)
        run(*self.cmd, "start", UNIT)

    def stop(self):
        run(*self.cmd, "stop", UNIT)

    def remove(self):
        run(*self.cmd, "disable", UNIT, check=False)
        self.unit.unlink(missing_ok=True)
        run(*self.cmd, "daemon-reload")


class Launchd:
    def __init__(self, root, mode):
        import pwd

        self.user = pwd.getpwuid(os.getuid()).pw_name
        agent = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")
        daemon = Path("/Library/LaunchDaemons") / (LABEL + ".plist")
        if agent.exists() and daemon.exists():
            raise RuntimeError("Both Link jobs exist. Resolve the conflict before upgrading.")
        existing = "service" if daemon.exists() else "desktop" if agent.exists() else None
        if existing and mode not in ("auto", existing):
            raise RuntimeError("Upgrade must keep the existing launchd mode")
        self.mode = existing or ("service" if mode == "service" else "desktop")
        service = self.mode == "service"
        self.unit = daemon if service else agent
        self.domain = "system" if service else f"gui/{os.getuid()}"
        self.cmd = ["sudo", "launchctl"] if service else ["launchctl"]
        self.current = root / "current"
        self.home = None
        if existing:
            job = plistlib.loads(self.unit.read_bytes())
            if job["Label"] != LABEL or (service and job.get("UserName") != self.user):
                raise RuntimeError("Existing launchd job belongs to a different user")
            self.home = service_home(job["ProgramArguments"], self.current)
        if service:
            run("sudo", "-v")
        elif run("launchctl", "print", self.domain, check=False).returncode:
            raise RuntimeError("Sign in to the desktop to install a LaunchAgent")

    def running(self):
        return run(*self.cmd, "print", f"{self.domain}/{LABEL}", check=False).returncode == 0

    def install(self, home):
        job = {
            "Label": LABEL,
            "ProgramArguments": [
                str(self.current / "bin/python"),
                "-I",
                "-u",
                "-m",
                "link_node",
                "serve",
                str(home),
                "--web",
                "8787",
            ],
            "EnvironmentVariables": {
                "HOME": str(Path.home()),
                "PATH": f"{Path.home()}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
            },
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},
            "ThrottleInterval": 5,
            "ExitTimeOut": 30,
        }
        if self.mode == "service":
            job["UserName"] = self.user
            with tempfile.NamedTemporaryFile() as tmp:
                plistlib.dump(job, tmp)
                tmp.flush()
                run(
                    "sudo",
                    "/usr/bin/install",
                    "-o",
                    "root",
                    "-g",
                    "wheel",
                    "-m",
                    "0644",
                    tmp.name,
                    str(self.unit),
                )
        else:
            self.unit.parent.mkdir(parents=True, exist_ok=True)
            with self.unit.open("xb") as f:
                plistlib.dump(job, f)

    def start(self):
        run(*self.cmd, "bootstrap", self.domain, str(self.unit))

    def stop(self):
        run(*self.cmd, "bootout", f"{self.domain}/{LABEL}")

    def remove(self):
        if self.mode == "service":
            run("sudo", "/bin/rm", str(self.unit))
        else:
            self.unit.unlink(missing_ok=True)


def switch(target, root, home, python, ready):
    current = root / "current"
    old = current.resolve(strict=True) if target.home else None
    if old and old.parent != (root / "releases").resolve():
        raise RuntimeError("Unknown existing installation. Refusing to replace it.")
    if not old and (current.exists() or current.is_symlink()):
        raise RuntimeError("Existing release has no matching job")
    active = target.running()
    if active:
        target.stop()
    created = False
    try:
        if not old:
            target.install(home)
            created = True
        link(current, python.parent.parent)
        target.start()
        ready()
        if old:
            link(root / "previous", old)
        if getattr(target, "enable_linger", False):
            run("loginctl", "enable-linger", str(os.getuid()))
    except BaseException:
        if target.running():
            target.stop()
        if old:
            link(current, old)
            if active:
                target.start()
        elif created:
            target.remove()
            current.unlink(missing_ok=True)
        raise


def discover(root, mode):
    return Launchd(root, mode) if sys.platform == "darwin" else Systemd(root, mode)
