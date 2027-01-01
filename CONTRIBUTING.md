# Contributing to Secure Redaction

Welcome! We appreciate contributions from developers, security researchers, linguists, accessibility advocates, and packagers.

## Getting Started

```bash
make setup
make test
make lint
make web-test
make scan
```

## Contribution Rules
1. **Never commit real sensitive documents or secrets**: All tests and bug reproductions must use synthetic data generated via [fixtures/synthetic/generator.py](fixtures/synthetic/generator.py).
2. **Developer Certificate of Origin (DCO)**: Sign off every commit (`git commit -s`). No CLA is required.
3. **Security-Critical Changes**: PRs touching `core/sanitize.py`, `core/verify.py`, `core/geometry.py`, `core/storage.py`, `core/worker.py`, `core/ingest.py`, `core/api/`, or `server/` require maintainer review (`.github/CODEOWNERS`) and adversarial/mutation tests.
4. **Safe PR Testing for Maintainers**: Never run untrusted fork PRs directly on your host machine—use [scripts/test_pr_isolated.sh](scripts/test_pr_isolated.sh) inside a `--network=none` container.

## Priority Contributor Tracks
- **Language & Entity Policies**: New regex/policy rules and synthetic test fixtures (`core/policy.py`, `fixtures/synthetic/`).
- **Offline OCR Adapters**: Additional pluggable `OcrEngine` backends (`core/ocr.py`).
- **Adversarial Fixtures**: New malformed, hidden-structure, or geometry edge cases (`tests/adversarial/`).
- **Accessibility & Localization**: Screen-reader, keyboard, contrast, and i18n support (`apps/web/`).
- **Packaging**: Cross-platform builds and container hardening (`deploy/`).
