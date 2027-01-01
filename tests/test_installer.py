"""Exercise package ownership and failure paths without controlling a real user service."""

import hashlib
import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from deploy import host_unix, host_windows, install_node


def test_choose_windows_host():
    choose = host_windows.choose_mode
    assert choose("auto", [], []) == "desktop"
    assert choose("service", [], []) == "service"
    assert choose("auto", ["link-node"], []) == "service"
    assert choose("auto", [], ["link-node"]) == "desktop"
    for mode, services, tasks in [
        ("auto", ["LinkNode"], ["link-node"]),
        ("desktop", ["link-node"], []),
        ("service", [], ["LinkNode"]),
        ("auto", [], ["LinkNode", "link-node"]),
        ("auto", ["link-node", "LinkNode"], []),
    ]:
        with pytest.raises(RuntimeError):
            choose(mode, services, tasks)


def test_wrapper_keeps_settings_and_uses_selected_interpreter():
    original = ET.fromstring("""<service><id>link-node</id><executable>old</executable>
    <arguments>old</arguments><env name="HOME" value="placeholder"/>
    <serviceaccount><user>LocalSystem</user></serviceaccount>
    <onfailure action="restart" delay="5 sec"/></service>""")
    new = ET.fromstring(host_windows.set_command(original, "installed", "-I -m link_node"))
    assert new.findtext("id") == "link-node"
    assert new.findtext("executable") == "installed"
    assert new.findtext("arguments") == "-I -m link_node"
    assert new.find("env").get("value") == "placeholder"
    assert new.find("onfailure").get("delay") == "5 sec"
    assert new.find("serviceaccount") is None


class Host:
    def __init__(self, home):
        self.home = home
        self.port = "8787"
        self.active = bool(home)
        self.calls = []

    def running(self):
        return self.active

    def start(self):
        self.calls.append("start")
        self.active = True

    def stop(self):
        self.calls.append("stop")
        self.active = False

    def install(self, home):
        self.calls.append("install")

    def configure(self, python, args):
        assert "-I" in args
        self.calls.append("configure")

    def remove(self):
        self.calls.append("remove")

    def restore(self):
        self.calls.append("restore")


def fail():
    raise RuntimeError("test startup failure")


@pytest.mark.parametrize("active", [False, True])
def test_windows_restore_only_after_switch(tmp_path, active):
    host = Host(tmp_path if active else None)
    with pytest.raises(RuntimeError, match="test startup"):
        host_windows.switch(host, tmp_path, tmp_path, tmp_path / "python.exe", fail)
    assert host.active == active
    assert host.calls == (
        ["stop", "configure", "start", "stop", "restore", "start"]
        if active
        else ["configure", "start", "stop", "restore"]
    )


@pytest.mark.skipif(os.name == "nt", reason="POSIX link and plist operations")
def test_upgrade_switches_only_after_staging_and_rolls_back(tmp_path):
    old = tmp_path / "releases/old"
    new = tmp_path / "releases/new"
    for folder in (old, new):
        folder.mkdir(parents=True)
    host = Host(tmp_path / "node")
    current = tmp_path / "current"
    host_unix.link(current, old)

    def broken_release():
        assert current.resolve() == new
        fail()

    with pytest.raises(RuntimeError, match="test startup"):
        host_unix.switch(host, tmp_path, host.home, new / "bin/python", broken_release)
    assert current.resolve() == old and host.running()
    assert host.calls == ["stop", "start", "stop", "start"]
    host_unix.switch(host, tmp_path, host.home, new / "bin/python", lambda: None)
    assert (tmp_path / "previous").resolve() == old
    assert current.resolve() == new


@pytest.mark.skipif(os.name == "nt", reason="POSIX launchers")
def test_systemd_custom_directory_and_existing_linger(tmp_path, monkeypatch):
    root = tmp_path / ".local/share/link-node"
    home = tmp_path / "one & two/节点 $dir"
    monkeypatch.setenv("HOME", str(tmp_path))

    def run(*cmd, **kwargs):
        return SimpleNamespace(returncode=1 if "cat" in cmd else 0, stdout="yes\n")

    monkeypatch.setattr(host_unix, "run", run)
    first = host_unix.Systemd(root, "service")
    first.install(home)
    again = host_unix.Systemd(root, "auto")
    assert again.home == home and again.mode == "service"
    assert not again.enable_linger
    first.unit.write_text("ExecStart=/bin/other serve /different")
    with pytest.raises(RuntimeError, match="release directory"):
        host_unix.Systemd(root, "auto")


@pytest.mark.skipif(os.name == "nt", reason="launchd")
@pytest.mark.parametrize("mode", ["desktop", "service"])
def test_launchd_user_and_argv(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("HOME", str(tmp_path))
    home = tmp_path / "workspace and data"
    root = tmp_path / ".local/share/link-node"
    daemon = tmp_path / "daemon.plist"

    def record(*args, **kwargs):
        if "/usr/bin/install" in args:
            daemon.write_bytes(Path(args[-2]).read_bytes())
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(host_unix, "run", record)
    t = host_unix.Launchd(root, mode)
    t.install(home)
    path = daemon if mode == "service" else t.unit
    data = plistlib.loads(path.read_bytes())
    assert data["RunAtLoad"] and data["KeepAlive"] == {"SuccessfulExit": False}
    assert host_unix.service_home(data["ProgramArguments"], root / "current") == home
    if mode == "service":
        assert t.domain == "system" and data["UserName"] == t.user
    else:
        assert "UserName" not in data and t.domain.startswith("gui/")
        assert host_unix.Launchd(root, "auto").home == home


def test_idle_check_refuses_busy_or_wrong_identity():
    info = {"healthy": True, "nodeId": "a", "agents": {"test": {"state": "idle"}}}
    install_node.check_idle(info, "a")
    with pytest.raises(RuntimeError, match="match"):
        install_node.check_idle(info, "b")
    info["agents"]["test"]["state"] = "running"
    with pytest.raises(RuntimeError, match="busy"):
        install_node.check_idle(info, "a")


def test_reject_damaged_or_unlisted_wheels(tmp_path):
    for name in ("README.md", "install_node.py", "test.whl"):
        (tmp_path / name).write_bytes(b"initial")
    digest = hashlib.sha256(b"initial").hexdigest()
    (tmp_path / "SHA256SUMS").write_text(
        "".join(f"{digest}  {p.name}\n" for p in tmp_path.iterdir())
    )
    (tmp_path / "test.whl").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Damaged"):
        install_node.verify_bundle(tmp_path)
    (tmp_path / "extra.whl").touch()
    with pytest.raises(ValueError, match="complete bundle"):
        install_node.verify_bundle(tmp_path)


@pytest.mark.skipif(not os.getenv("LINK_TEST_BUNDLE"), reason="requires an extracted bundle")
def test_real_offline_node(tmp_path, monkeypatch):
    bundle = Path(os.environ["LINK_TEST_BUNDLE"]).resolve()
    monkeypatch.setattr(install_node, "BUNDLE", bundle)
    exe = install_node.stage(tmp_path / "installation")
    home = tmp_path / "data"
    cli = [exe, "-I", "-m", "link_node"]
    subprocess.run([*cli, "bootstrap", home, "sample", "bot"], check=True)
    version = next(bundle.glob("link_node-*.whl")).name.split("-")[1]
    with subprocess.Popen([*cli, "serve", home, "--web", "0"]) as proc:
        try:
            deadline = time.monotonic() + 20
            while not (home / "console.url").exists():
                assert proc.poll() is None and time.monotonic() < deadline
                time.sleep(0.15)
            subprocess.run([*cli, "status", home, "--expect-version", version], check=True)
            bad = subprocess.run([*cli, "status", home, "--expect-version", "0.0.0"], check=False)
            assert bad.returncode != 0
            second = subprocess.run(
                [sys.executable, "-I", bundle / "install_node.py", "--help"], check=False
            )
            assert second.returncode == 0
        finally:
            proc.terminate()


@pytest.mark.skipif(os.name != "nt", reason="Windows Task Scheduler")
def test_desktop_definition_without_registration(tmp_path):
    import win32com.client

    scheduler = win32com.client.Dispatch("Schedule.Service")
    scheduler.Connect()
    target = host_windows.Desktop(scheduler, None, None)
    assert target.job.Principal.LogonType == 3
    assert target.job.Principal.RunLevel == 0
    assert target.job.Triggers.Item(1).Type == 9
    assert target.job.Settings.RestartCount == 3
    host_windows.check_user(target.user)
    args = subprocess.list2cmdline(
        ["-I", "-m", "link_node", "serve", str(tmp_path), "--web", "8787"]
    )
    assert host_windows.identify(args) == (tmp_path, "8787")
    with pytest.raises(RuntimeError):
        host_windows.identify("-m other serve testing --web 8787")


@pytest.mark.skipif(os.name == "nt", reason="POSIX ps")
def test_refuse_upgrading_from_a_running_node(monkeypatch):
    monkeypatch.setattr(install_node.os, "getppid", lambda: 118)
    parents = {118: "84 sh", 84: "1 python -I -m link_node serve example --web 0"}

    def parent(args, **kwargs):
        return SimpleNamespace(stdout=parents[int(args[args.index("-p") + 1])])

    monkeypatch.setattr(install_node.subprocess, "run", parent)
    with pytest.raises(RuntimeError, match="outside"):
        install_node.require_independent_terminal()


def test_early_exit_before_stop(tmp_path, monkeypatch):
    pytest.importorskip("link_node.config")
    from link_node.config import initialize

    data = tmp_path / "data"
    initialize(data, "existing", ["bot"], human="owner")
    active = Host(data)
    adapter = host_windows if os.name == "nt" else host_unix
    monkeypatch.setitem(sys.modules, adapter.__name__.split(".")[-1], adapter)
    monkeypatch.setattr(adapter, "discover", lambda root, mode: active)
    monkeypatch.setattr(install_node, "require_independent_terminal", lambda: None)
    monkeypatch.setattr(
        install_node,
        "status",
        lambda home: {
            "nodeId": "existing",
            "healthy": True,
            "agents": {"bot": {"state": "running"}},
        },
    )
    args = SimpleNamespace(mode="auto", upgrade=True, home=None, node_id=None)
    before = (data / "node.json").read_bytes()
    with pytest.raises(RuntimeError, match="busy"):
        install_node.activate(args, tmp_path)
    args.home = tmp_path / "other"
    with pytest.raises(RuntimeError, match="different"):
        install_node.activate(args, tmp_path)
    assert not active.calls
    assert not args.home.exists() and (data / "node.json").read_bytes() == before


def test_ready_check_rejects_old_node(tmp_path, monkeypatch):
    local = pytest.importorskip("link_node.local")
    monkeypatch.setattr(local, "console_ready", lambda home: True)
    target = Host(tmp_path)
    monkeypatch.setattr(
        install_node,
        "status",
        lambda home: {"nodeId": "test", "version": "1", "healthy": True, "agents": {}},
    )
    with pytest.raises(RuntimeError, match="Unexpected Node"):
        install_node.wait_ready(target, tmp_path, "test", "2")
