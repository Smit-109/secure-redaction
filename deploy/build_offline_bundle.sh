#!/usr/bin/env bash
set -euo pipefail

OUT_DIR="${1:-dist/offline-bundle}"
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ -e "$OUT_DIR" ]]; then
  echo "Choose a new output directory to prevent mixing releases." >&2
  exit 1
fi
test -s "$ROOT_DIR/apps/web/dist/index.html" || { echo "Build the web UI first." >&2; exit 1; }
mkdir -p "${OUT_DIR}/wheels" "${OUT_DIR}/ui"

if [ -d "${ROOT_DIR}/apps/web/dist" ]; then
  cp -R "${ROOT_DIR}/apps/web/dist/." "${OUT_DIR}/ui/"
fi

PYTHON_BIN="${ROOT_DIR}/.venv/bin/python"
if [ ! -x "${PYTHON_BIN}" ]; then
  PYTHON_BIN="python3"
fi

if [[ $# -eq 2 ]]; then
  cp "$2" "$OUT_DIR/wheels/"
elif [[ $# -lt 2 ]]; then
  "$PYTHON_BIN" -m pip wheel --no-deps --wheel-dir "$OUT_DIR/wheels" "$ROOT_DIR"
else
  exit 1
fi
wheels=("$OUT_DIR"/wheels/secure_redaction-*.whl)
[[ ${#wheels[@]} == 1 && -f "${wheels[0]}" ]]
"$PYTHON_BIN" -m pip download --only-binary=:all: --dest "$OUT_DIR/wheels" "${wheels[0]}[ocr]"

(
  cd "${OUT_DIR}"
  find . -type f ! -name "SHA256SUMS" -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
)

echo "Offline bundle created at ${OUT_DIR}"
