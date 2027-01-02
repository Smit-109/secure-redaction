# Secure Redaction

[![CI](https://github.com/Smit-109/secure-redaction/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Smit-109/secure-redaction/actions/workflows/ci.yml) · [Apache 2.0](LICENSE) · [Release history](https://github.com/Smit-109/secure-redaction/releases) · [First issues](https://github.com/Smit-109/secure-redaction/issues?q=is%3Aopen+label%3A%22good+first+issue%22)

**Redact PDFs and images locally, then check the exported file.** Review suggested masks, draw any missing ones and save an image-only PDF, PNG or JPEG with a verification receipt.

**Pre-release software.** Start with synthetic data. Independent security review is pending. Verification checks the output against the masks you approved. It cannot tell you whether you selected every sensitive detail.

[Interactive example](https://smit-109.github.io/secure-redaction/) · [Discussions](https://github.com/Smit-109/secure-redaction/discussions) · [Download main source ZIP](https://github.com/Smit-109/secure-redaction/archive/refs/heads/main.zip) · [Install from source](#quickstart) · [Contribute](CONTRIBUTING.md) · [Maintainer guide](docs/MAINTAINER.md)

![Synthetic demo showing two contact suggestions, a manual mask for a missed ID, and verified output](docs/screenshots/demo.gif)

The detector found the email and phone but missed the fictional ID. The reviewer added a third mask. The final preview shows the public header and footer still visible.

## Key Properties
- **Offline & privacy by default**: Runs locally with zero accounts, zero telemetry, and no outbound network calls at runtime.
- **High-assurance raster reconstruction**: Rebuilds PDFs strictly from sanitized pixels—stripping source streams, fonts, incremental history, attachments, annotations, forms, JavaScript, and metadata (`core/sanitize.py`).
- **Independent multi-stack verification**: Fails closed if `pypdf`, `pikepdf`, or Poppler (`pdfinfo` / `pdftotext` / `pdftoppm`) detect forbidden structures, residual text, pixel leakage, or parser disagreement (`core/verify.py`).
- **Local detection with mandatory human review**: Born-digital extraction (`pdfminer.six`), offline OCR (`rapidocr-onnxruntime`), and policy regexes emit masked previews (`a***d`) that require human Accept/Reject before export.
- **Minimal verification receipts**: Public receipts record output SHA-256, policy ID/version, OCR coverage counts, verification checks, and optional Ed25519 signatures—never source filenames, source hashes, extracted text, or coordinates.
- **Accessible keyboard-first UI**: React/TypeScript workbench (`apps/web/`) with light/dark themes, keyboard navigation/box entry, and verified-only export gating.

## Screenshots (Synthetic Data)

![Review workbench (light theme)](docs/screenshots/workbench_review_light.png)
![Verified output preview (dark theme)](docs/screenshots/workbench_verified_dark.png)

## Quickstart

### Prerequisites
- Python `3.11+`
- System Poppler utilities (`poppler-utils` on Debian/Ubuntu, `poppler` via Homebrew on macOS) for independent third-stack verification
- Node.js `22.12+` (only required to build/develop the web UI)

### Start the workbench

On Linux or macOS, run this from a trusted copy of the extracted project with Python 3.11, Node 22.12+ and Poppler installed.

```bash
bash scripts/start.sh
```

The first run installs dependencies in `.workbench/` and needs internet access. Later launches reuse the build unless the setup inputs change. For a different port use `PORT=8766 bash scripts/start.sh`. The printed sample path points to a fictional PDF. For development, follow [CONTRIBUTING.md](CONTRIBUTING.md).

Open the local URL printed after **Open UI**. Keep that URL private because it includes your session token. Select the generated `basic_canary.pdf`, click **Detect Local Text & OCR**, review the two contact suggestions and draw a box over the fictional ID. Click **Burn Masks & Verify Output**. Inspect the verified preview and download both files. Stop the server with Ctrl+C.

### CLI & Batch Workflow

These examples assume the developer environment from `make setup`. For the launcher installation, replace `.venv/bin/` with `.workbench/env/bin/`.

```bash
# 1. Inspect document bounds and hidden-structure warnings safely
.venv/bin/secure-redaction inspect input.pdf

# 2. Detect emails/phones/IDs locally (born-digital + offline RapidOCR)
.venv/bin/secure-redaction detect input.pdf --plan-out plan.json

# 3. Review plan.json: mark suggested regions "accepted" or "rejected"
#    Or create a manual region plan directly:
.venv/bin/secure-redaction plan-init input.pdf --out plan.json --region 0:norm:0.10,0.12,0.55,0.18

# 4. Burn masks, reconstruct, verify across independent stacks, and emit receipt
.venv/bin/secure-redaction redact input.pdf --plan plan.json --out redacted.pdf --receipt receipt.json

# 5. Independently verify an exported PDF and its receipt
.venv/bin/secure-redaction verify redacted.pdf --plan plan.json
.venv/bin/secure-redaction receipt-verify receipt.json redacted.pdf
```

See [docs/QUICKSTART.md](docs/QUICKSTART.md), [docs/OFFLINE_INSTALL.md](docs/OFFLINE_INSTALL.md), and [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

## Architecture Overview
```
untrusted input ─▶ quarantine + magic/limit check (core/ingest.py)
                ─▶ isolated render & text/OCR detect (core/render.py, extract.py, ocr.py, detect.py)
                ─▶ human review & source-bound plan (core/plan.py)
                ─▶ pixel burn + fresh PDF/image build (core/sanitize.py)
                ─▶ multi-stack fail-closed verifier (core/verify.py: pypdf + pikepdf + Poppler)
                ─▶ atomic promote + minimal receipt (core/storage.py, receipt.py)
```

## Contributing
We welcome open-source contributions! Read [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- Run `make test`, `make lint`, `make web-test`, and `make scan` before opening a PR.
- Never submit real confidential documents in issues, fixtures, or PRs—use [fixtures/synthetic/generator.py](fixtures/synthetic/generator.py).

## Explicit Limitations & Non-Claims
- **Raster tradeoff**: High-assurance raster mode removes selectable text and document structure/accessibility tags from exported PDFs.
- **Detection scope**: Local text/OCR + regex detection assists human review and is not infallible; human review is required by default.
- **Storage cleanup**: Temporary workspaces are deleted on completion, cancellation, or error, without claiming physical SSD block erasure.
- **Experimental team mode**: Optional multi-tenant self-hosting ([server/](server/), [deploy/docker-compose.team.yml](deploy/docker-compose.team.yml)) is disabled by default and requires independent security review and operator IdP JWKS setup before production deployment.
- **No compliance certification**: This project has not undergone an external third-party security certification and does not provide legal advice or regulatory compliance guarantees.
