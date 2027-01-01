# Contributing to Secure Redaction

See [docs/OSS_CONTRIBUTING.md](docs/OSS_CONTRIBUTING.md) for full contributor guidelines, DCO sign-off requirements (`git commit -s`, no CLA), and security-critical review rules.

## Priority Contributor Tracks
- **Language & Entity Policies**: New regex/policy rules and synthetic test fixtures (`core/policy.py`, `fixtures/synthetic/`).
- **Offline OCR Adapters**: Additional pluggable `OcrEngine` backends (`core/ocr.py`).
- **Adversarial Fixtures**: New malformed, hidden-structure, or geometry edge cases (`tests/adversarial/`).
- **Accessibility & Localization**: Screen-reader, keyboard, contrast, and i18n support (`apps/web/`).
- **Packaging**: Cross-platform builds and container hardening (`deploy/`).
