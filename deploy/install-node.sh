#!/usr/bin/env bash
# Install a Link Node release and run it as a per-user systemd service.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
root="$HOME/.local/share/link-node"
home="${LINK_NODE_HOME:-$HOME/.link/node}"
config="$home/node.json"
if [[ ! -f "$config" && -z "${LINK_NODE_ID:-}" ]]; then
    echo "首次安装请设置 LINK_NODE_ID，并可选设置 LINK_NODE_AGENTS 和 LINK_NODE_JOIN_LINK。" >&2
    echo "已有配置时只需设置 LINK_NODE_HOME。" >&2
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
"$release/bin/python" -m pip install --no-index --find-links="$PWD" link-node link-mcp
"$release/bin/python" -m pip check
if [[ ! -f "$config" ]]; then
    read -r -a agents <<< "${LINK_NODE_AGENTS:-}"
    bootstrap=(bootstrap "$home" "$LINK_NODE_ID")
    if ((${#agents[@]})); then
        bootstrap+=("${agents[@]}")
    fi
    bootstrap+=(--human "${LINK_NODE_OWNER:-owner}")
    if [[ -n "${LINK_NODE_JOIN_LINK:-}" ]]; then
        bootstrap+=(--join "$LINK_NODE_JOIN_LINK")
    fi
    "$release/bin/python" -m link_node "${bootstrap[@]}"
fi
if [[ -L "$root/current" ]]; then
    select_release "$(readlink -e "$root/current")" previous
fi
select_release "$release" current
sed "s|%h/.link/node|$home|g" link-node.service \
    >"$HOME/.config/systemd/user/link-node.service"
systemctl --user daemon-reload
systemctl --user enable link-node.service
version=$("$release/bin/python" -I -c 'from link_node.version import NODE_VERSION; print(NODE_VERSION)')
if systemctl --user restart link-node.service; then
    for _ in {1..60}; do
        if [[ -S "$home/node.sock" ]] &&
            "$release/bin/link_node" console "$home" >/dev/null 2>&1 &&
            "$release/bin/link_node" status "$home" --expect-version "$version" >/dev/null 2>&1; then
            echo "Link Node $version is ready for $home on localhost:8787."
            echo "To configure an IDE, run $root/current/bin/link_node install-mcp $home AGENT --client CLIENT"
            exit 0
        fi
        sleep 0.5
    done
fi
if [[ -L "$root/previous" ]]; then
    select_release "$(readlink -e "$root/previous")" current
    systemctl --user restart link-node.service
    echo "Restored the previous Node release." >&2
fi
echo "Link Node did not become ready. Check: journalctl --user -u link-node.service" >&2
exit 1
