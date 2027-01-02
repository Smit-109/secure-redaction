# Roadmap

## Completed Locally (Pre-Release Candidate `0.1.0-rc.1`)
- **M0 (Foundation)**: ADRs (`work/DECISIONS.md`), JSON schemas (`core/schemas/`), reproducible synthetic adversarial corpus (`fixtures/synthetic/generator.py`), CI & secret scanning.
- **M1 (PDF Vertical Slice & CLI)**: Isolated ingestion/rendering, coordinate transforms (CropBox, `/Rotate`, negative origin), pixel-burned PDF reconstruction, multi-stack verification (`pypdf` + `pikepdf` + Poppler), atomic promotion, and minimal/Ed25519 receipts.
- **M2 (Local UI & Offline Detection)**: `pdfminer.six` extraction, offline `rapidocr-onnxruntime` adapter, policy regex detection, hardened `127.0.0.1` loopback FastAPI service, and accessible React/TypeScript UI (`apps/web/`).
- **M3 (Batch, Images, Benchmarks & Packaging)**: Batch prepare/apply manifests, PNG/JPEG metadata stripping & export, Python SDK (`core/sdk.py`), 1/10/100-page + subgroup benchmarks, offline wheel bundle builder.
- **M4 (Optional Self-Hosted Team Mode — Experimental)**: Multi-tenant SQLite store, RBAC, uploader/reviewer separation, quotas, tamper-evident hash-chained audit log, backup/restore, container compose.

## Open Milestones & Contributor Opportunities
- **Cross-Platform Runner Verification (`A21`)**: Extend passing native macOS and Windows unit checks to packaged CLI smoke tests (`cross-platform-smoke` in `.github/workflows/ci.yml`).
- **Independent Human Security Audit & User Validation**: External code/security review and real-world workflow trials before removing `experimental` / `rc` labels.
- **Language & Entity Policy Packs**: International identifiers, multilingual OCR adapters (e.g., optional Tesseract/Paddle adapters), and expanded synthetic adversarial fixtures.
- **Searchable Safe Export (Future Research)**: Separate format-specific threat model and verifier before ever supporting selectable text in sanitized outputs.
- **Full IdP JWKS Integration for Team Mode**: RS256/EdDSA OIDC discovery and JWKS verification for multi-tenant deployments.
