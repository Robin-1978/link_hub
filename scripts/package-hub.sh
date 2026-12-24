#!/usr/bin/env bash
# Build an offline Linux relay bundle using only universal wheels.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p dist
stage=$(mktemp -d dist/hub-build.XXXXXXXX)
python3 -m pip wheel --no-deps --wheel-dir "$stage" ./link_hub
python3 -m pip download --no-deps --only-binary=:all: --platform any --implementation py \
    --abi none --dest "$stage" 'websockets==15.0.1'
cp deploy/{hub.example.json,link-hub.service,install-hub.sh} "$stage"
cp docs/internal-release.md "$stage/README.md"
(
    cd "$stage"
    wheel=(link_hub-*-py3-none-any.whl)
    version=${wheel[0]#link_hub-}
    version=${version%%-*}
    sha256sum ./*.whl hub.example.json install-hub.sh link-hub.service README.md >SHA256SUMS
    archive="link-hub-server-$version.tar.gz"
    tar -czf "../$archive" ./*.whl hub.example.json install-hub.sh link-hub.service README.md SHA256SUMS
    sha256sum "../$archive"
)
