#!/usr/bin/env bash
# Build a platform-specific offline Node bundle with its Python dependencies.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p dist
stage=$(mktemp -d dist/node-build.XXXXXXXX)
trap 'rm -rf "$stage"' EXIT
# Keep local build trees and bytecode out of both distribution wheels.
for pkg in link_node link_mcp; do
    mkdir "$stage/$pkg"
    cp "$pkg"/*.py "$pkg/pyproject.toml" "$stage/$pkg/"
done
cp -r link_node/web "$stage/link_node/"
python3 -m pip wheel --wheel-dir "$stage" "$stage/link_node" "$stage/link_mcp"
cp deploy/{link-node.service,install-node.sh,install-node-windows.ps1,update-node-windows.ps1} "$stage"
cp docs/internal-release.md "$stage/README.md"
chmod +x "$stage/install-node.sh"
(
    cd "$stage"
    sha256sum ./*.whl install-node.sh install-node-windows.ps1 update-node-windows.ps1 link-node.service README.md >SHA256SUMS
    version=$(basename link_node-*-py3-none-any.whl | sed -E 's/^link_node-([^-]+)-.*/\1/')
    archive="../link-node-$version-$(python3 -c 'import sysconfig; print(sysconfig.get_platform())').tar.gz"
    tar -czf "$archive" ./*.whl install-node.sh install-node-windows.ps1 update-node-windows.ps1 link-node.service README.md SHA256SUMS
    sha256sum "$archive"
)
