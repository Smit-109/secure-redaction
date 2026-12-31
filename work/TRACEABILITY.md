# Requirements & Acceptance Traceability Matrix

Legend: `NOT_STARTED` | `IN_PROGRESS` | `IMPLEMENTED` | `VERIFIED`

## Product Requirements (PRODUCT.md)

| ID | Requirement Summary | Target Module(s) | Verification Test(s) | Status |
|---|---|---|---|---|
| R01 | Import local PDF, identify format/limits, reject malformed/unsupported/encrypted safely | `core/ingest.py` | `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| R02 | Render pages with crop/rotation/zoom/coordinate transforms; manual rect selection, undo, navigation, keyboard | `core/render.py`, `core/geometry.py`, `apps/web/` | `tests/unit/test_geometry.py`, `apps/web/src/App.test.tsx` | `VERIFIED` |
| R03 | Local text extraction and OCR suggestions; regex for emails/phones/identifiers; confidence/coverage; mandatory human review | `core/extract.py`, `core/ocr.py`, `core/detect.py`, `core/policy.py` | `tests/integration/test_detect_ocr.py` | `VERIFIED` |
| R04 | Versioned redaction plans bound to source digest; stale plans invalidated; original never modified | `core/plan.py`, `schemas/plan.schema.json` | `tests/unit/test_plan.py` | `VERIFIED` |
| R05 | Export fresh PDF from sanitized pixels; burn masks before encoding; strip original images/OCR/metadata/attachments; preserve page size | `core/sanitize.py` | `tests/integration/test_pdf_pipeline.py`, `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| R06 | Independent verifier checks structure, allowed objects, decoded regions, forbidden structures, fixture canaries; fail closed | `core/verify.py` | `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| R07 | Show source/output preview, warnings, verification status; atomic export only after passing checks | `core/jobs.py`, `core/api/local_app.py`, `apps/web/` | `tests/integration/test_pdf_pipeline.py`, `tests/integration/test_api_security.py`, `apps/web/src/App.test.tsx` | `VERIFIED` |
| R08 | Minimal receipt (output hash, policy/version, coverage, verifier version, checks); no sensitive fields in public receipt | `core/receipt.py`, `schemas/receipt.schema.json` | `tests/unit/test_receipt.py` | `VERIFIED` |
| R09 | CLI batch mode with explicit policy, dry run, review manifest, machine-readable errors, nonzero exit | `cli/main.py`, `core/batch.py`, `core/policy.py` | `tests/integration/test_cli_batch_and_images.py` | `VERIFIED` |
| R10 | Local storage lifecycle, configurable retention, cleanup on cancel/crash; no SSD erasure promise | `core/storage.py`, `core/api/local_app.py` | `tests/integration/test_api_security.py`, `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| R11 | Optional self-hosted team mode: RBAC, reviewer separation, tenant isolation, audit, quotas, backup/restore, OIDC/JWT | `server/app.py`, `server/store.py`, `server/auth.py` | `tests/integration/test_team_isolation.py` | `VERIFIED` |
| R12 | Accessibility, localization-ready structure, clear errors, dark/light theme, keyboard-first workflows | `apps/web/src/App.tsx`, `apps/web/src/styles.css` | `apps/web/src/App.test.tsx` | `VERIFIED` |

## Acceptance & Adversarial Tests (TESTS.md)

| ID | Test Requirement | Target Test File / Evidence | Status |
|---|---|---|---|
| A01 | Source unchanged after success/failure | `tests/integration/test_pdf_pipeline.py` | `VERIFIED` |
| A02 | Manual region removes visible canary | `tests/integration/test_pdf_pipeline.py` | `VERIFIED` |
| A03 | Independent text extraction cannot recover canary | `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| A04 | Decoded image contains only expected masked pixels in region | `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| A05 | Original streams and attachments absent | `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| A06 | Metadata and incremental history absent | `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| A07 | Rotated/cropped pages map correctly | `tests/unit/test_geometry.py`, `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| A08 | Overlapping masks and edge pixels | `tests/unit/test_geometry.py`, `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| A09 | Scanned PDF OCR review | `tests/integration/test_detect_ocr.py` | `VERIFIED` |
| A10 | Low-confidence/failed OCR clearly disclosed | `tests/integration/test_detect_ocr.py` | `VERIFIED` |
| A11 | Malformed and encrypted inputs rejected | `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| A12 | Resource exhaustion bounded | `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| A13 | Cancellation/crash leaves no releasable partial output | `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| A14 | Stale plan rejected | `tests/unit/test_plan.py` | `VERIFIED` |
| A15 | Verifier disagreement blocks export | `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| A16 | Receipt digest mismatch detected | `tests/unit/test_receipt.py` | `VERIFIED` |
| A17 | Logs and public receipts omit sensitive strings | `tests/unit/test_receipt.py`, `tests/adversarial/test_privacy_and_logs.py` | `VERIFIED` |
| A18 | Runtime works with network disabled | `tests/integration/test_offline.py` | `VERIFIED` |
| A19 | CLI exit codes and atomic writes | `tests/integration/test_pdf_pipeline.py`, `tests/integration/test_cli_batch_and_images.py` | `VERIFIED` |
| A20 | Keyboard-only workflow | `apps/web/src/App.test.tsx` | `VERIFIED` |
| A21 | Cross-platform install smoke tests | `deploy/build_offline_bundle.sh` (Linux verified; Windows/macOS CI/runners pending) | `IN_PROGRESS` |
| A22 | Hostile filenames and symlinks | `tests/adversarial/test_redaction_guarantees.py` | `VERIFIED` |
| A23 | XSS/CSRF/origin protection | `tests/integration/test_api_security.py`, `apps/web/src/App.test.tsx` | `VERIFIED` |
| A24 | Reproducible fixture generation | `tests/unit/test_fixtures.py` | `VERIFIED` |
| A25 | Tenant isolation before team release | `tests/integration/test_team_isolation.py` | `VERIFIED` |
