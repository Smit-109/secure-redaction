# Offline Installation & Packaging Guide

Secure Redaction runs completely offline at runtime after dependencies are installed.

## Building an Offline Bundle (Linux, Python 3.11)

```bash
# On a staging machine with network access:
(cd apps/web && npm ci && npm run build)
./deploy/build_offline_bundle.sh dist/offline-bundle-new
```

This collects:
1. Python wheels (`pip download`) for `.[ocr]`
2. Built static React UI (`apps/web/dist/`)
3. Source wheel for `secure-redaction`
4. `SHA256SUMS` for integrity verification before transfer to an air-gapped machine

## Air-Gapped Install

Use a matching OS, architecture and Python version. The release workflow targets Linux x86-64 with Python 3.11. Install Poppler separately before disconnecting. Extract the tarball, change into the directory containing `SHA256SUMS`, `wheels/` and `ui/`, then run

```bash
sha256sum -c SHA256SUMS
python3.11 -m venv .venv
.venv/bin/pip install --no-index --find-links ./wheels 'secure-redaction[ocr]'
.venv/bin/secure-redaction --version
.venv/bin/secure-redaction serve --ui-dist "$PWD/ui"
```

System prerequisites for third-stack Poppler verification (`poppler-utils`):
- Linux (Debian/Ubuntu): `sudo apt-get install poppler-utils`
- macOS (Homebrew): `brew install poppler`
- Windows: Poppler binaries on `PATH` (if omitted, verification fails closed with `POPPLER_UNAVAILABLE_FAIL_CLOSED` unless `--allow-degraded-verifier` is explicitly passed for 2-stack `pypdf` + `pikepdf` verification).
