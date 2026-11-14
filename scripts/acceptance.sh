#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PYTHON_BIN="${PYTHON:-python3}"
exec "$PYTHON_BIN" -B "$SCRIPT_DIR/acceptance.py" "$@"
