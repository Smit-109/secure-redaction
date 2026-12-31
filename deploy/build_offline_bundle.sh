#!/usr/bin/env bash
set -euo pipefail

OUT_DIR="${1:-dist/offline-bundle}"
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

mkdir -p "${OUT_DIR}/wheels" "${OUT_DIR}/ui"

if [ -d "${ROOT_DIR}/apps/web/dist" ]; then
  cp -R "${ROOT_DIR}/apps/web/dist/." "${OUT_DIR}/ui/"
fi

PYTHON_BIN="${ROOT_DIR}/.venv/bin/python"
if [ ! -x "${PYTHON_BIN}" ]; then
  PYTHON_BIN="python3"
fi

"${PYTHON_BIN}" -m pip wheel --no-deps --wheel-dir "${OUT_DIR}/wheels" "${ROOT_DIR}"
"${PYTHON_BIN}" -m pip download --dest "${OUT_DIR}/wheels" "${ROOT_DIR}[ocr]"

(
  cd "${OUT_DIR}"
  find . -type f ! -name "SHA256SUMS" -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
)

echo "Offline bundle created at ${OUT_DIR}"
