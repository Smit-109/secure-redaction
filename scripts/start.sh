#!/usr/bin/env bash
# Build a dedicated workbench without changing the contributor's venv or node_modules.
set -euo pipefail
cd "$(dirname "$0")/.."
for bin in python3.11 node npm pdfinfo pdftotext pdftoppm; do
  command -v "$bin" >/dev/null || {
    echo "Missing $bin. Install Python 3.11, Node 22.12+ with npm, and Poppler. See README.md." >&2
    exit 1
  }
done
node -e 'const [m,n]=process.versions.node.split(".").map(Number); if(m<22 || (m===22 && n<12)) process.exit(1)' ||
  { echo "Use Node 22.12 or newer." >&2; exit 1; }
umask 077
state=.workbench
mkdir -p "$state"
stamp=$(python3.11 - <<'PY'
import hashlib
from pathlib import Path
h = hashlib.sha256()
for p in sorted([Path("pyproject.toml"),Path("scripts/start.sh"),*Path("apps/web").glob("*.json"),
                 Path("apps/web/index.html"),Path("apps/web/vite.config.ts"),*Path("apps/web/src").rglob("*")]):
    if p.is_file():
        h.update(str(p).encode())
        h.update(p.read_bytes())
print(h.hexdigest())
PY
)
if [[ ! -x "$state/env/bin/secure-redaction" || ! -s "$state/web/dist/index.html" ||
      ! -f "$state/stamp" || $(cat "$state/stamp") != "$stamp" ]]; then
  echo "Setting up local dependencies. This step requires internet access."
  python3.11 -m venv "$state/env"
  "$state/env/bin/python" -m pip install -e '.[ocr]'
  mkdir -p "$state/web/dist"
  # Never reuse source files removed since the previous build.
  build=$(mktemp -d "$state/build.XXXXXXXX")
  trap 'rm -rf "$build"' EXIT
  cp -R apps/web/src "$build/"
  cp apps/web/{package.json,package-lock.json,tsconfig.json,index.html,vite.config.ts} "$build/"
  (cd "$build" && npm ci --ignore-scripts --no-audit --no-fund && npm run build)
  cp -R "$build/dist/." "$state/web/dist/"
  printf '%s\n' "$stamp" > "$state/stamp"
  rm -rf "$build"
  trap - EXIT
fi
"$state/env/bin/python" -c 'from pathlib import Path; from fixtures.synthetic.generator import generate_synthetic_corpus; print("Fictional sample:",generate_synthetic_corpus(Path(".workbench/samples").resolve()).basic_pdf)'
exec "$state/env/bin/secure-redaction" serve --ui-dist "$PWD/$state/web/dist" --port "${PORT:-8765}"
