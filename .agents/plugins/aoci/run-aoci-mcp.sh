#!/bin/sh
set -eu
SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
REPO_ROOT="$(CDPATH= cd -- "$SCRIPT_DIR/../../.." && pwd)"
AOCI_BIN="${AOCI_BIN:-}"
if [ -z "$AOCI_BIN" ]; then
  if command -v aoci >/dev/null 2>&1; then
    AOCI_BIN="$(command -v aoci)"
  elif [ -n "${HOME:-}" ] && [ -x "${HOME}/.local/bin/aoci" ]; then
    AOCI_BIN="${HOME}/.local/bin/aoci"
  else
    echo "aoci binary not found in PATH or \$HOME/.local/bin/aoci" >&2
    exit 127
  fi
fi
exec "$AOCI_BIN" --repo "$REPO_ROOT" mcp
