# Offline Installation & Packaging Guide

Secure Redaction runs completely offline at runtime after dependencies are installed.

## Building an Offline Bundle (Linux / macOS / Windows)

```bash
# On a staging machine with network access:
./deploy/build_offline_bundle.sh dist/offline-bundle
```

This collects:
1. Python wheels (`pip download`) for `.[ocr]`
2. Built static React UI (`apps/web/dist/`)
3. Source wheel for `secure-redaction`
4. `SHA256SUMS` for integrity verification before transfer to an air-gapped machine

## Air-Gapped Install

```bash
sha256sum -c SHA256SUMS
python3 -m venv .venv
.venv/bin/pip install --no-index --find-links ./wheels secure-redaction[ocr]
```

System prerequisites for third-stack Poppler verification (`poppler-utils`):
- Linux (Debian/Ubuntu): `sudo apt-get install poppler-utils`
- macOS (Homebrew): `brew install poppler`
- Windows: Poppler binaries on `PATH` (if omitted, verification fails closed with `POPPLER_UNAVAILABLE_FAIL_CLOSED` unless `--allow-degraded-verifier` is explicitly passed for 2-stack `pypdf` + `pikepdf` verification).
