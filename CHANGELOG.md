# Changelog

## [0.1.0-rc.1] — Local Pre-Release Candidate (Unpublished)

### Packaging and release checks
- Include the five runtime schemas in the wheel and verify an installed copy outside the checkout.
- Show the candidate version in the CLI and workbench. Check the tag, changelog and web versions before building release assets.

### Supported Formats (High-Assurance Raster Mode)
- **PDF** (born-digital and scanned PDFs; encrypted PDFs rejected safely)
- **PNG** and **JPEG** (EXIF-transposed and metadata-stripped on export)

### Implemented Capabilities
- Isolated subprocess inspection, rendering, text extraction, and offline RapidOCR (`core/`).
- Source-bound versioned redaction plans, pixel-burned raster PDF/image reconstruction, and multi-stack fail-closed verification (`pypdf` + `pikepdf` + Poppler CLI).
- Privacy-preserving minimal receipts with optional Ed25519 signing.
- Loopback FastAPI service (`127.0.0.1`, per-session Bearer token, `Host`/`Origin`/`Referer` guards) and accessible React/TypeScript workbench (`apps/web/`).
- Batch CLI (`batch-prepare`, `batch-apply`), Python SDK (`core/sdk.py`), CycloneDX SBOM generator, and offline bundle builder.

### Experimental Features
- **Optional Self-Hosted Team Mode (`server/`, `deploy/docker-compose.team.yml`)**: Multi-tenant SQLite store, RBAC, uploader/reviewer separation, quotas, hash-chained audit log, and HS256 JWT verifier. Marked experimental pending independent human security review and operator IdP JWKS integration.
- **Cross-Platform Packaging**: Verified on Linux x86_64; macOS and Windows CI jobs (`cross-platform-smoke`) require execution on native runners.
