#!/bin/sh
set -eu

# Install the provider bridges in the current user's data directory. This
# script never changes provider login files or Link Node configuration.
umask 077

DATA_HOME=${XDG_DATA_HOME:-"$HOME/.local/share"}
BASE=${LINK_NODE_ADAPTER_HOME:-"$DATA_HOME/link-node"}
NPM=${LINK_NODE_NPM:-npm}
BIN_DIR=${LINK_NODE_BIN_DIR:-"$HOME/.local/bin"}

mkdir -p "$BASE/claude-acp" "$BASE/pi-acp" "$BIN_DIR"

"$NPM" install --prefix "$BASE/claude-acp" --omit=optional --no-audit --no-fund \
  @agentclientprotocol/claude-agent-acp@0.120.1
"$NPM" install --prefix "$BASE/pi-acp" --no-audit --no-fund \
  pi-acp@0.0.36

cat > "$BASE/claude-acp/link-claude-acp" <<'SH'
#!/bin/sh
set -eu
DATA_HOME=${XDG_DATA_HOME:-"$HOME/.local/share"}
BASE=${LINK_NODE_ADAPTER_HOME:-"$DATA_HOME/link-node"}
export CLAUDE_CODE_EXECUTABLE=${CLAUDE_CODE_EXECUTABLE:-"$(command -v claude)"}
exec "${LINK_NODE_NODE:-node}" \
  "$BASE/claude-acp/node_modules/@agentclientprotocol/claude-agent-acp/dist/index.js" "$@"
SH

cat > "$BASE/pi-acp/link-pi-acp" <<'SH'
#!/bin/sh
set -eu
DATA_HOME=${XDG_DATA_HOME:-"$HOME/.local/share"}
BASE=${LINK_NODE_ADAPTER_HOME:-"$DATA_HOME/link-node"}
export PI_ACP_PI_COMMAND=${PI_ACP_PI_COMMAND:-"$(command -v pi)"}
export PI_SKIP_VERSION_CHECK=${PI_SKIP_VERSION_CHECK:-1}
exec "${LINK_NODE_NODE:-node}" "$BASE/pi-acp/node_modules/pi-acp/dist/index.js" "$@"
SH

chmod 700 "$BASE/claude-acp/link-claude-acp" "$BASE/pi-acp/link-pi-acp"
ln -sfn "$BASE/claude-acp/link-claude-acp" "$BIN_DIR/claude-agent-acp"
ln -sfn "$BASE/pi-acp/link-pi-acp" "$BIN_DIR/pi-acp"

printf '%s\n' "Installed Claude Code ACP and Pi ACP in $BASE"
printf '%s\n' "Ensure $BIN_DIR is on PATH, then run:"
printf '%s\n' '  python -m link_node probe-acp claude'
printf '%s\n' '  python -m link_node probe-acp pi'
