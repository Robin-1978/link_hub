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
"$release/bin/python" -m pip install --no-index --find-links="$PWD" link-node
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
systemctl --user enable --now link-node.service
for _ in {1..60}; do
    if [[ -f "$home/node.lock" && -f "$home/node.sock" ]]; then
        echo "Link Node service is running for $home on localhost:8787."
        exit 0
    fi
    sleep 0.5
done
echo "Link Node did not become ready. Check: journalctl --user -u link-node.service" >&2
exit 1
