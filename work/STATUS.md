# Project Status

**Current Milestone**: M0–M5 Local Implementation Complete (Awaiting Owner Review & Independent Human Security Review Before Any Public Release)
**Last Updated**: 2026-12-31

## Observed Verification Results (Final Run)
- **Lint**: `.venv/bin/ruff check core cli fixtures tests benchmarks server scripts` -> Exit 0 (`All checks passed!`)
- **Python Test Suite**: `.venv/bin/pytest -v` -> Exit 0 (`35 passed in 41.30s`)
  - Unit & Property (`test_geometry.py`, `test_plan.py`, `test_receipt.py`, `test_fixtures.py`): 10 passed
  - Integration (`test_pdf_pipeline.py`, `test_detect_ocr.py`, `test_api_security.py`, `test_offline.py`, `test_cli_batch_and_images.py`, `test_team_isolation.py`): 11 passed
  - Adversarial, Fuzzing & Mutation (`test_redaction_guarantees.py`, `test_privacy_and_logs.py`, `test_fuzz_and_extra_mutations.py`): 14 passed (includes Hypothesis binary fuzzing, negative MediaBox origin + rotation, embedded raster image canary + Ghostscript 4th-stack check, `/ExtGState` & standalone pixel-leak mutations)
- **Web UI Tests, `axe-core` Audit & Build** (`apps/web/`):
  - `npm test` (Vitest + Testing Library + `axe-core` WCAG audit): Exit 0 (`2 passed`, `0` axe-core violations)
  - `npm run lint` (`tsc --noEmit`): Exit 0
  - `npm run build` (`tsc -b && vite build`): Exit 0 (`dist/index.html`, `dist/assets/*.css`, `dist/assets/*.js`)
- **Live Browser & Loopback E2E**:
  - `google-chrome --headless=new --dump-dom` against live `secure-redaction serve` rendered the React SPA cleanly (`HEADLESS_CHROME_LIVE_UI_RENDER_OK`)
  - Full E2E HTTP session (`open -> detect -> review -> redact -> export -> receipt -> delete`) + CLI `verify`/`receipt-verify` passed
- **Offline Bundle & Air-Gapped Install**:
  - `./deploy/build_offline_bundle.sh dist/offline-bundle` + `sha256sum -c SHA256SUMS` + `pip install --no-index --find-links ... secure-redaction[ocr]` -> `AIRGAPPED_INSTALL_OK`
- **Labeled Subgroup Detection & 1/10/100p Benchmarks** (`work/benchmark_results.json`):
  - `born_digital`, `clean_scan`, `low_contrast_scan`: precision `1.0`, recall `1.0` across synthetic `email`, `phone`, `government_id`, `ip_address` fixtures
  - 100p born-digital (150 DPI): preview `2.17s` / verified export `14.80s`; 100p scanned (150 DPI): preview `2.82s` / verified export `16.95s`
- **SBOM**: `work/sbom.cdx.json` (CycloneDX 1.5 JSON)
- **Security/QA Agent Review (`uaf-reviewer`)**:
  - Identified and verified fixes for: `pdfminer.six` double-rotation on rotated/cropped PDFs (`core/geometry.py`, `core/extract.py`), negative `pad_px` validation (`core/geometry.py`, `core/jobs.py`, `core/api/local_app.py`, `cli/main.py`), Poppler fail-closed default when unavailable (`core/verify.py`), EXIF-transposed JPEG isolation (`core/ingest.py`), quarantine SHA-256 TOCTOU check (`core/jobs.py`, `core/detect.py`), IPv6 `[::1]` Host parsing (`core/api/local_app.py`), team server upload streaming/atomic `BEGIN IMMEDIATE` quota+audit/re-approval lock (`server/app.py`, `server/store.py`, `server/auth.py`), and UI DPI invalidation (`apps/web/src/App.tsx`).
- **Web UI Tests & Build** (`apps/web/`):
  - `npm test` (Vitest + Testing Library): Exit 0 (`2 passed`)
  - `npm run lint` (`tsc --noEmit`): Exit 0
  - `npm run build` (`tsc -b && vite build`): Exit 0 (`dist/index.html`, `dist/assets/*.css`, `dist/assets/*.js`)
- **Benchmark Run** (`benchmarks/run_benchmarks.py --pages 1 10 100 --dpi 150 --repeats 1` on Linux 16-core x86_64):
  - 1p born-digital: preview `0.0986s`, verified export `0.3558s`, output `14,835 B`, fidelity outside mask `0.9995`
  - 10p born-digital: preview `0.2961s`, verified export `1.7241s`, output `145,547 B`, fidelity outside mask `0.9995`
  - 100p born-digital: preview `2.1711s`, verified export `14.7991s`, output `1,453,117 B`
  - 1p scanned: preview `0.1001s`, verified export `0.3511s`, OCR detect `2.6904s` (1/1 page OCR), output `8,470 B`
  - 10p scanned: preview `0.3585s`, verified export `1.7035s`, output `81,906 B`
  - 100p scanned: preview `2.8161s`, verified export `16.9519s`, output `816,716 B`
  - Peak self RSS: `204,100 KB` (~199 MiB)
  - Raw JSON: `work/benchmark_results.json`
- **Live Loopback `serve` + `apps/web/dist/` Smoke Check**: Passed (`GET /` serves built SPA HTML; `GET /api/health` returns `{"status": "ok", "offline": true, "auth_required": true}`).
- **SBOM**: `scripts/generate_sbom.py --out work/sbom.cdx.json` -> CycloneDX 1.5 JSON with `271` components.

## Completed Milestones
- [x] **M0**: Dependency/license evaluation, ADRs (`work/DECISIONS.md`), JSON schemas (`schemas/`), deterministic synthetic corpus (`fixtures/synthetic/generator.py`), CI workflow (`.github/workflows/ci.yml`), `.gitignore`
- [x] **M1**: PDF CLI vertical slice (`core/` + `cli/main.py`) with isolated worker execution, sanitized raster reconstruction, multi-stack verification (`pypdf` + `pikepdf` + Poppler), atomic promotion, and minimal/Ed25519 receipts
- [x] **M2**: Local text extraction (`core/extract.py`), offline RapidOCR adapter (`core/ocr.py`), policy regex detector (`core/detect.py`, `core/policy.py`), hardened loopback FastAPI service (`core/api/local_app.py`), and accessible React/TypeScript UI (`apps/web/`)
- [x] **M3**: Batch policy manifests (`core/batch.py`, `cli/main.py` `batch-prepare`/`batch-apply`), PNG/JPEG export & metadata stripping, Python SDK (`core/sdk.py`), benchmark suite (`benchmarks/run_benchmarks.py`), threat/quickstart/offline docs (`docs/`), offline bundle builder (`deploy/build_offline_bundle.sh`)
- [x] **M4**: Optional self-hosted multi-tenant team mode (`server/store.py`, `server/auth.py`, `server/app.py`, `server/asgi.py`), RBAC + reviewer separation, tenant isolation, quotas, tamper-evident hash-chained audit log, SQLite backup/restore, hardened container compose (`deploy/Dockerfile.team`, `deploy/docker-compose.team.yml`)
- [x] **M5 (Local Readiness)**: CycloneDX SBOM (`scripts/generate_sbom.py`), OSS maintainer templates (`docs/`, `.github/`), release checklist (`docs/RELEASE_CHECKLIST.md`)

## Unresolved Risks & Remaining Human Gates
- **Public Release Blocked Pending Human/Owner Gates**:
  1. Independent human security review has **not** been performed (and is never fabricated).
  2. Parallel market validation (8–10 real interviews) has **not** been performed.
  3. Explicit owner authorization is required before adding `LICENSE` / `NOTICE`, committing/pushing to a remote repository, or publishing releases.
- **Technical / Platform Limits**:
  - High-assurance raster mode removes selectable text and accessibility tags in output PDFs (explicitly disclosed in UI, CLI, and receipts).
  - Non-POSIX platforms lack `resource.setrlimit` process memory/CPU enforcement in `core/worker.py`.
  - When host Poppler CLI tools (`pdfinfo`, `pdftotext`, `pdftoppm`) are absent, third-stack Poppler verification fails closed (`POPPLER_UNAVAILABLE_FAIL_CLOSED`) unless `--allow-degraded-verifier` is explicitly passed (`DEGRADED_TOOL_UNAVAILABLE`).
  - Team OIDC/JWT currently ships with HS256 offline verification; production RS256/EdDSA JWKS verification should be wired to the operator's IdP keys before internet-facing deployment.
