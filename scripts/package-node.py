"""Build an offline Node and MCP bundle using the target platform's Python."""

import hashlib
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


def package():
    DIST.mkdir(exist_ok=True)
    windows = os.name == "nt"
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
        scripts = (
            ["install-node-windows.ps1", "update-node-windows.ps1"]
            if windows
            else ["install-node.sh", "link-node.service"]
        )
        for script in scripts:
            shutil.copy2(ROOT / "deploy" / script, bundle)
        version = next(bundle.glob("link_node-*.whl")).name.split("-")[1]
        platform = sysconfig.get_platform()
        python = f"{sys.version_info.major}.{sys.version_info.minor}"
        guide = (ROOT / "docs/node-service.md").read_text(encoding="utf-8")
        (bundle / "README.md").write_text(
            f"Link Node {version} · {platform} · Python {python}\n\n{guide}", encoding="utf-8"
        )
        with (bundle / "SHA256SUMS").open("w", encoding="ascii", newline="\n") as manifest:
            for path in sorted(bundle.iterdir()):
                if path.name != "SHA256SUMS":
                    manifest.write(
                        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
                    )
        return shutil.make_archive(
            str(DIST / f"link-node-{version}-{platform}"), "zip" if windows else "gztar", bundle
        )


if __name__ == "__main__":
    print(package())
