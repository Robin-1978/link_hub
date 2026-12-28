#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PYTHON=${PYTHON:-"$ROOT/.venv/bin/python"}

if [[ ! -x "$PYTHON" ]]; then
  echo "missing Python environment: $PYTHON" >&2
  exit 1
fi

cd "$ROOT"
"$PYTHON" scripts/generate_protocol.py --check
if "$PYTHON" -m ruff --version >/dev/null 2>&1; then
  "$PYTHON" -m ruff check link_node tests
elif command -v ruff >/dev/null 2>&1; then
  ruff check link_node tests
else
  echo "ruff is required for release checks" >&2
  exit 1
fi
"$PYTHON" -m pip check
"$PYTHON" -m pytest -q

if [[ -f /ssd/ssd-cache/per-mobile/env.sh ]]; then
  # The Android toolchain is provided by the build machine. Do not install or
  # download a second SDK as part of a release check.
  source /ssd/ssd-cache/per-mobile/env.sh
  (cd link_app && flutter analyze)
fi

echo "Link Hub release checks passed"
