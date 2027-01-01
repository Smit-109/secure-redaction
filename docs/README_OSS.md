# Secure Redaction — Verifiable Document Disclosure

An offline-capable, open-source redaction workbench for PDFs and images. Instead of drawing cosmetic overlays over source documents, Secure Redaction burns masks into isolated RGB24 pixel buffers, reconstructs a brand-new minimal artifact from scratch, verifies the output with multiple independent parsers/renderers, and emits a privacy-preserving verification receipt.

## Key Properties
- **Privacy by default**: 100% local execution with no mandatory cloud, accounts, or outbound network calls at runtime.
- **High-assurance raster reconstruction**: Strips source streams, fonts, incremental history, attachments, annotations, forms, JavaScript, and metadata (`core/sanitize.py`).
- **Independent multi-stack verification**: Fails closed if `pypdf`, `pikepdf`, or Poppler (`pdfinfo` / `pdftotext` / `pdftoppm`) detect forbidden structures, text, pixel leakage, or parser disagreement (`core/verify.py`).
- **Local detection + mandatory review**: Born-digital text extraction (`pdfminer.six`), offline OCR (`rapidocr-onnxruntime`), and policy regexes emit masked previews requiring human Accept/Reject before export.
- **Privacy-preserving receipts**: Public receipts record output SHA-256, policy ID/version, OCR coverage counts, verification checks, and optional Ed25519 signatures—never source filenames, source hashes, extracted text, or coordinates.

## Screenshots (Synthetic Data)
- Review workbench (light theme): ![Review workbench](screenshots/workbench_review_light.png)
- Verified output preview (dark theme): ![Verified output preview](screenshots/workbench_verified_dark.png)

## Quickstart

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e ".[ocr,dev]"

# Launch local loopback workbench (127.0.0.1 only, per-session Bearer token)
cd apps/web && npm install && npm run build && cd ../..
.venv/bin/secure-redaction serve --port 8765
```

CLI workflow:
```bash
.venv/bin/secure-redaction detect input.pdf --plan-out plan.json
# Review plan.json: mark suggested regions "accepted" or "rejected"
.venv/bin/secure-redaction redact input.pdf --plan plan.json --out redacted.pdf --receipt receipt.json
.venv/bin/secure-redaction verify redacted.pdf --plan plan.json
.venv/bin/secure-redaction receipt-verify receipt.json redacted.pdf
```

See [docs/QUICKSTART.md](QUICKSTART.md), [docs/OFFLINE_INSTALL.md](OFFLINE_INSTALL.md), and [docs/THREAT_MODEL.md](THREAT_MODEL.md).

## Explicit Limitations
- **Raster tradeoff**: High-assurance raster mode removes selectable text and document structure/accessibility tags from exported PDFs.
- **Detection scope**: Automated text/OCR + regex detection is assistive and not infallible; human review is required by default.
- **Storage cleanup**: Temporary workspaces are purged on completion, cancellation, or error, without claiming physical SSD block erasure.
- **Experimental team mode**: Optional multi-tenant self-hosting (`server/`, `deploy/docker-compose.team.yml`) is disabled by default and requires independent security review and operator IdP setup before production use.
- **No compliance certification**: This tool does not provide legal advice or regulatory compliance certification.
