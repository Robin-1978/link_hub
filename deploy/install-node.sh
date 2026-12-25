#!/usr/bin/env bash
# Install a Link Node release and run it as a per-user systemd service.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
root="$HOME/.local/share/link-node"
home="${LINK_NODE_HOME:-$HOME/.link/node}"
config="$home/node.json"
if [[ ! -f "$config" ]]; then
    echo "Create $config first, or set LINK_NODE_HOME to the Node directory." >&2
    exit 1
fi
if ! command -v systemctl >/dev/null || ! systemctl --user show-environment >/dev/null 2>&1; then
    echo "A user systemd session is required for the Link Node service." >&2
    exit 1
fi
mkdir -p "$root/releases" "$HOME/.config/systemd/user"
select_release() {
    local target=$1 name=$2
    ln -s "$target" "$root/$name.new.$$"
    mv -Tf "$root/$name.new.$$" "$root/$name"
}
release=$(mktemp -d "$root/releases/node.XXXXXXXX")
python3 -m venv "$release"
"$release/bin/python" -m pip install --no-index --find-links="$PWD" link-node
"$release/bin/python" -m pip check
if [[ -L "$root/current" ]]; then
    select_release "$(readlink -e "$root/current")" previous
fi
select_release "$release" current
sed "s|%h/.link/node|$home|g" link-node.service \
    >"$HOME/.config/systemd/user/link-node.service"
systemctl --user daemon-reload
systemctl --user enable --now link-node.service
echo "Link Node service is running for $home on localhost:8787."
