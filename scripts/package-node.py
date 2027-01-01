"""Build an offline Node and MCP bundle for the current OS, CPU and Python ABI."""

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"

# Official WinSW 2.12.0 release and its MIT license. No downloads at install time.
WINSW = {
    "WinSW-x64.exe": (
        "https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe",
        "05b82d46ad331cc16bdc00de5c6332c1ef818df8ceefcd49c726553209b3a0da",
    ),
    "WinSW-LICENSE.txt": (
        "https://raw.githubusercontent.com/winsw/winsw/v2.12.0/LICENSE.txt",
        "1cdf703c10a70e5973bf3acf2a5eeabe7746237155b92db2034aeae26fdf7802",
    ),
}


def package():
    DIST.mkdir(exist_ok=True)
    windows = os.name == "nt"
    target = sysconfig.get_platform()
    if windows and target != "win-amd64":
        raise SystemExit("Windows bundles currently require x64 Python")
    if sys.platform == "darwin":
        target = "macos-" + platform.machine()
    with tempfile.TemporaryDirectory(dir=DIST) as tmp:
        stage = Path(tmp)
        bundle = stage / "bundle"
        bundle.mkdir()
        packages = []
        for name in ("link_node", "link_mcp"):
            src, dst = ROOT / name, stage / name
            dst.mkdir()
            for path in [*src.glob("*.py"), src / "pyproject.toml"]:
                shutil.copy2(path, dst)
            packages.append(str(dst))
        shutil.copytree(ROOT / "link_node/web", stage / "link_node/web")
        subprocess.run(
            [sys.executable, "-m", "pip", "wheel", "--wheel-dir", str(bundle), *packages],
            check=True,
        )
        scripts = ["install_node.py"]
        if windows:
            scripts += ["install-node-windows.ps1", "update-node-windows.ps1", "host_windows.py"]
            for name, (url, digest) in WINSW.items():
                with urllib.request.urlopen(url, timeout=90) as response:
                    data = response.read()
                if hashlib.sha256(data).hexdigest() != digest:
                    raise SystemExit(f"WinSW checksum mismatch: {name}")
                (bundle / name).write_bytes(data)
        else:
            scripts += ["install-node.sh", "host_unix.py"]
            if sys.platform != "darwin":
                scripts.append("link-node.service")
        for script in scripts:
            shutil.copy2(ROOT / "deploy" / script, bundle)
        version = next(bundle.glob("link_node-*.whl")).name.split("-")[1]
        python = f"{sys.version_info.major}.{sys.version_info.minor}"
        guide = (ROOT / "docs/node-service.md").read_text(encoding="utf-8")
        (bundle / "README.md").write_text(
            f"Link Node {version} · {target} · Python {python}\n\n{guide}", encoding="utf-8"
        )
        with (bundle / "SHA256SUMS").open("w", encoding="ascii", newline="\n") as manifest:
            for path in sorted(bundle.iterdir()):
                if path.name != "SHA256SUMS":
                    manifest.write(
                        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
                    )
        archive = DIST / f"link-node-{version}-{target}-py{python}"
        return shutil.make_archive(str(archive), "zip" if windows else "gztar", bundle)


if __name__ == "__main__":
    print(package())
