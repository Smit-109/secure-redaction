#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
python -m venv "$tmp/env"
if [[ $# -eq 0 ]]; then
  python -m pip wheel --no-deps -w "$tmp" "$root"
  set -- "$tmp"/secure_redaction-*.whl
fi
[[ $# == 1 && -f "$1" ]]
"$tmp/env/bin/python" -m pip install "${1}[ocr]"
cd "$tmp"
env -u PYTHONPATH "$tmp/env/bin/python" -I "$root/scripts/smoke_package.py"
