# Quickstart & Limitations

## Local CLI Workflow

```bash
# 1. Inspect an untrusted document safely
secure-redaction inspect input.pdf

# 2. Detect emails/phones/IDs locally (born-digital + offline RapidOCR)
secure-redaction detect input.pdf --plan-out plan.json --findings-out findings.json

# 3. Review plan.json (change "suggested" regions to "accepted" or "rejected")
# Or create a manual plan directly:
secure-redaction plan-init input.pdf --out plan.json --region 0:norm:0.10,0.12,0.55,0.18

# 4. Redact, reconstruct fresh raster PDF, verify independently, and emit minimal receipt
secure-redaction redact input.pdf --plan plan.json --out redacted.pdf --receipt receipt.json

# 5. Independently verify an exported PDF and its receipt
secure-redaction verify redacted.pdf --plan plan.json
secure-redaction receipt-verify receipt.json redacted.pdf
```

## Local Web Workbench (Loopback Only)

```bash
# Build static UI once (Node.js required only at build time)
cd apps/web && npm install && npm run build && cd ../..

# Launch 127.0.0.1 loopback workbench with per-session bearer token
secure-redaction serve --port 8765
```

## Explicit Limitations
- High-assurance raster mode converts pages into RGB24 pixel buffers, burns masks into pixels, and writes a fresh image-only PDF. This removes selectable text and document structure/accessibility tags.
- Automated detection uses local text extraction, offline OCR, and configured regex rules; it is **not** guaranteed to find every sensitive entity. Human review is required by default.
- Local temp cleanup removes temporary files on completion/cancel/error, but cannot guarantee physical block erasure on SSDs with wear leveling.
- No legal compliance or security certification is claimed.
