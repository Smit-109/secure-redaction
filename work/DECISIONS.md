# Architecture Decision Records (ADRs) & Assumptions

## Assumptions Log
- **A-01 (Runtime Environment)**: Target local workstation runs Linux (observed Ubuntu / kernel `7.0.0-48-generic`, 16 cores, 30 GiB RAM, Python `3.11.16` in `.venv`, Node `v24.21.0`, Poppler `26.01.0`, Ghostscript `10.06.0`). Cross-platform packaging and Windows/macOS checks are flagged where Linux-specific `resource.setrlimit` / `os.fork` isolation is used, with graceful degradation and explicit capability reporting on non-POSIX hosts.
- **A-02 (No Root / System Installs)**: Development proceeds in a project-local `.venv` without modifying system packages or requiring `sudo`. OCR uses Apache-2.0 `rapidocr-onnxruntime` with bundled ONNX models (fully offline) rather than requiring system `tesseract-ocr`.
- **A-03 (No Public Release / Remote Actions)**: Local `git init` may be used for version tracking and pre-commit ignore checks, while no remote repository, push, or public release is created without explicit owner authorization.
- **A-04 (License Target)**: Proposed `Apache-2.0` license per `ARCHITECTURE.md` and `DECISIONS_AND_LIMITS.md` (final `LICENSE` / `NOTICE` publication remains subject to owner authorization per `GITHUB.md`).

---

## ADR-001: Language, Core & UI Stack
- **Status**: Accepted
- **Context**: `ARCHITECTURE.md` proposes Python core, typed API, React/TypeScript UI, and local loopback service.
- **Decision**:
  - Core & CLI: Python 3.11+ (`core/`, `cli/`) using `pydantic`, `jsonschema`, `typer`, `rich`.
  - Loopback API: `fastapi` + `uvicorn` bound strictly to `127.0.0.1` with per-session bearer token and strict `Origin`/`Host` validation.
  - Web UI: React + TypeScript + Vite (`apps/web/`) served by Vite in dev or built static bundle served by the local loopback service for offline use.
- **Consequences**: Single shared `core/` powers CLI, batch jobs, and local UI with identical schemas, limits, and verification rules.

## ADR-002: Dependency Selection & License Compatibility
- **Status**: Accepted (verified 2026-12-31 against installed `.venv` metadata)
- **Context**: All dependencies must be compatible with proposed `Apache-2.0` licensing, actively maintained, and operate 100% offline. Avoid AGPL/GPL library linking (e.g., reject `PyMuPDF`/`fitz` AGPL-3.0).
- **Selected Libraries**:
  - `pikepdf==10.21.0` (`MPL-2.0`, wraps `libqpdf` Apache-2.0) — PDF inspection and clean from-scratch output PDF construction.
  - `pypdf==7.4.2` (`BSD-3-Clause`) — independent pure-Python PDF structural parser and text extractor for verification.
  - `pypdfium2==5.16.1` (`Apache-2.0 / BSD-3-Clause`) — primary in-sandbox rasterizer for PDF pages.
  - `pdfminer.six==20260107` (`MIT`) — character/word bounding-box extraction for born-digital text suggestions.
  - `pillow==13.0.0` (`MIT-CMU`) — pixel manipulation, mask burning, image normalization.
  - `rapidocr-onnxruntime==1.4.4` (`Apache-2.0`) + `onnxruntime==1.32.0` (`MIT`) — offline OCR adapter with bundled models.
  - `cryptography==51.0.1` (`Apache-2.0 OR BSD-3-Clause`) — Ed25519 receipt signing and SHA-256 digests.
  - Poppler CLI tools (`pdftoppm`, `pdftotext`, `pdfimages`, `pdfinfo` v26.01.0) — invoked strictly as separate external subprocesses (`shell=False`) as an independent third parser/renderer in verification.
- **Rejected Alternatives**: `PyMuPDF` (AGPL-3.0 incompatibility), `img2pdf` (LGPL-3.0), cloud OCR APIs (violates offline/privacy-by-default principle).

## ADR-003: High-Assurance Sanitized Raster Reconstruction
- **Status**: Accepted
- **Context**: Visual black rectangles, PDF redaction annotations before flattening, cropping, or encryption are unsafe (`SECURITY.md`).
- **Decision**:
  1. Render source pages to RGB24 pixel buffers in an isolated worker process at deterministic DPI (default 200 DPI for export, configurable 150-300 DPI).
  2. Transform canonical normalized / PDF-point redaction rectangles into exact pixel coordinates accounting for `MediaBox`, `CropBox`, and `/Rotate`, clamping to page bounds and expanding fractional boundaries outward (`floor` min, `ceil` max) so edge/anti-aliased pixels are covered rather than clipped short.
  3. Overwrite (`burn`) masked pixel regions directly in the RGB buffer with solid opaque fill `(0, 0, 0)` before encoding.
  4. Construct a **brand-new** PDF via `pikepdf.Pdf.new()` containing ONLY `/Catalog`, `/Pages`, `/Page` (preserving original target physical `/MediaBox` size in points), `/Contents` (`q w 0 0 h 0 0 cm /Im0 Do Q`), and lossless `/FlateDecode` RGB24 `/Image` XObjects. Explicitly omit `/Info`, `/Metadata`, `/StructTreeRoot`, `/Outlines`, `/AcroForm`, `/Annots`, `/Names`, `/OpenAction`, `/AA`, `/OCProperties`, `/PieceInfo`, `/SMask`, `/Mask`, `/Alternates`, fonts, and text operators.
- **Tradeoff**: Sacrifices selectable text and screen-reader tags in output PDF (explicitly disclosed in UI, CLI summary, and receipt).

## ADR-004: Independent Multi-Stack Fail-Closed Verification
- **Status**: Accepted
- **Context**: R06 and A15 require independent verification and fail-closed behavior on parser disagreement or structure violations.
- **Decision**: Verification runs against the candidate output PDF in a separate inspection pass using multiple independent stacks:
  1. **Structure & Allowlist Check (`pypdf` + `pikepdf`)**: Confirm page count matches plan, `/MediaBox` dimensions match within 1 pt tolerance, zero forbidden root/page/object keys (no `/AcroForm`, `/Annots`, `/JavaScript`, `/JS`, `/OpenAction`, `/AA`, `/EmbeddedFiles`, `/Names`, `/Metadata`, `/StructTreeRoot`, `/OCProperties`, `/Outlines`, `/PieceInfo`, `/Font`, `/SMask`, `/Mask`, `/Alternates`), single `/FlateDecode` RGB `/Image` per page, and zero incremental PDF revisions (`%%EOF` count == 1, no `/Prev`).
  2. **Independent Text Check (`pypdf` + `pdfminer.six` + Poppler `pdftotext` when present)**: Confirm 0 extracted characters across all pages.
  3. **Independent Decoded Pixel Check (`pikepdf` decoded stream + Poppler `pdftoppm`/`pdfimages` when present)**: Confirm decoded output image pixels inside every planned mask rectangle (inset by safe 1px interior or exact pixel bounds matching renderer scale) contain ONLY the exact mask RGB value `(0, 0, 0)` (zero leakage), and confirm independent Poppler rasterization agrees with expected mask region color.
  4. **Canary Check (fixture/verification mode)**: Confirm configured synthetic canaries are absent from raw PDF bytes, decompressed streams, and extracted text.
  5. **Atomic Release**: Output is written to a private temp file and promoted via `os.replace` ONLY if every mandatory check passes.

## ADR-005: Process & Filesystem Isolation Boundaries
- **Status**: Accepted
- **Context**: Malicious PDFs can trigger parser bugs, decompression bombs, symlink races, or path traversal (`SECURITY.md`, A11, A12, A22).
- **Decision**:
  - Untrusted input validation runs before parsing: reject non-regular files, symlinks to outside/untrusted targets (resolve via `O_NOFOLLOW` / `Path.is_symlink()` checks on components or explicit safe-path policy), oversized files, invalid `%PDF-` header, and encrypted PDFs.
  - Parsing, rendering, text extraction, and OCR run in isolated subprocess workers (`subprocess.run(..., shell=False)`) with sanitized environment, `RLIMIT_AS` / `RLIMIT_CPU` / `RLIMIT_FSIZE` (on POSIX), wall-clock timeouts, private `0700` temp directories, and guaranteed cleanup on completion, cancel, or failure.
  - Never interpolate file paths into shell strings, never log document text or extracted findings, and never execute document contents.

## ADR-006: Privacy-Preserving Receipts & Versioned Plans
- **Status**: Accepted
- **Context**: R04, R08, A14, A16, A17 forbid sensitive text, filenames, source hashes, or coordinates in public receipts by default.
- **Decision**:
  - `RedactionPlan` (`schemas/plan.schema.json`) binds strictly to `source_sha256`, `page_count`, and per-page geometry signatures; any mismatch at apply time fails closed (stale plan).
  - Public `RedactionReceipt` (`schemas/receipt.schema.json`) contains ONLY `schema_version`, `receipt_id`, `created_at`, `output_sha256`, `policy_id`, `policy_version`, `verifier_version`, `page_count`, `redaction_region_count`, `ocr_coverage` summary (aggregate counts/status, no text), `checks` (pass/fail booleans and codes), `limitations` disclosure, and optional Ed25519 `signature`. No source filename, no source hash, no extracted text, no region coordinates.
  - Optional private audit record is written only when explicitly requested by the operator to a separate path.
