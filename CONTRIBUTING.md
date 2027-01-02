# Contributing to Secure Redaction

Welcome! We appreciate contributions from developers, security researchers, linguists, accessibility advocates, and packagers.

## Your first pull request

1. Choose an [open starter issue](https://github.com/Smit-109/secure-redaction/issues?q=is%3Aopen+label%3A%22good+first+issue%22). Check for an existing PR and comment with your proposed change. Use [Discussions](https://github.com/Smit-109/secure-redaction/discussions) for questions.
2. Fork the project on GitHub. Clone your fork and run `git switch -c fix/short-description`. Read the [Developer Certificate of Origin](https://developercertificate.org/) before signing off.
3. Follow setup below. Change one thing and add a test where appropriate. Use fictional data. Keep session links and private files out of screenshots.
4. Review `git diff`, stage only intended files, then use `git commit -s -m "test: describe the change"` if you certify the DCO. Run `git push -u origin HEAD`.
5. Open a PR against `Smit-109/secure-redaction:main`. Link the issue, explain what changed and list tests run or skipped. A first-time contributor may need to wait for a maintainer to authorize CI.
6. Respond to review feedback on the same branch. The maintainer reviews and merges external PRs. Merged work is credited in [project history](https://github.com/Smit-109/secure-redaction/graphs/contributors).

## Getting Started

Use Python 3.11, Node 22.12+ with npm, Make and Poppler. Run these commands from a trusted checkout.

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
