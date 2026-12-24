#!/usr/bin/env bash
# Stage a private venv, validate the real configuration, then atomically select it.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
root="$HOME/.local/share/link-hub"
config="$HOME/.config/link-hub/hub.json"
if [[ ! -f "$config" ]]; then
    echo "Create $config from hub.example.json first." >&2
    exit 1
fi
mkdir -p "$root/releases"
select_release() {
    local target=$1 name=$2
    ln -s "$target" "$root/$name.new.$$"
    mv -Tf "$root/$name.new.$$" "$root/$name"
}

case ${1:-install} in
    install)
        sha256sum -c SHA256SUMS
        release=$(mktemp -d "$root/releases/hub.XXXXXXXX")
        python3 -m venv "$release"
        "$release/bin/python" -m pip install --no-index --find-links="$PWD" link-hub
        "$release/bin/python" -m pip check
        ;;
    rollback)
        release=$(readlink -e "$root/previous") || {
            echo "No previous release" >&2
            exit 1
        }
        ;;
    *) echo "Usage: $0 [install|rollback]" >&2; exit 2 ;;
esac

"$release/bin/link_hub" --check "$config"
if [[ -L "$root/current" ]]; then
    select_release "$(readlink -e "$root/current")" previous
fi
select_release "$release" current
echo "Selected $release. Restart link-hub.service to use it."
