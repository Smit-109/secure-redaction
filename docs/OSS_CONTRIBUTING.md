# Contributing to Secure Redaction

Thank you for contributing!

## Principles
- **Privacy & Safety First**: Never commit real sensitive documents, extracted text, private receipts, local SQLite databases, or machine-specific paths. All tests must use synthetic fixtures (`fixtures/synthetic/generator.py`).
- **DCO Sign-Off**: Proposed Developer Certificate of Origin (`git commit -s`), no CLA.
- **Verification Gates**: Security-critical changes (`core/sanitize.py`, `core/verify.py`, `core/geometry.py`, `core/storage.py`, `server/`) require adversarial/mutation tests and review.

## Contributor Tracks
- Language & entity regex/policy packs
- Pluggable offline OCR adapters
- Synthetic adversarial PDF/image fixtures
- Accessibility & localization improvements (`apps/web/`)
- Cross-platform packaging (`deploy/`)
