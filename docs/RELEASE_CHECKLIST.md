# Release Readiness Checklist (M5)

- [x] Core CLI, local loopback API, accessible web UI, batch manifest, image formats, and optional team mode implemented locally
- [x] Unit, property, fuzz, mutation, integration, offline, API security, UI keyboard/`axe-core` a11y, and tenant isolation suites passing
- [x] Real benchmark report captured on 1/10/100-page & subgroup synthetic corpus (`work/benchmark_results.json`)
- [x] CycloneDX SBOM generator (`scripts/generate_sbom.py`), secret scanner (`scripts/secret_scan.py`), isolated PR tester (`scripts/test_pr_isolated.sh`), and synthetic UI screenshots (`docs/screenshots/`) committed
- [x] Apache-2.0 `LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES.md`, `README.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `GOVERNANCE.md`, `ROADMAP.md`, `CHANGELOG.md`, and `.github/CODEOWNERS` ready
- [ ] **PUBLIC LAUNCH GATE**: Independent human security review (never fabricated)
- [ ] **PUBLIC LAUNCH GATE**: Parallel market/user validation interviews (8–10 real interviews)
- [x] Baseline macOS and Windows unit smoke jobs [passed on c146c0c](https://github.com/Smit-109/secure-redaction/actions/runs/53186497182). Branch protection and private vulnerability reporting were enabled at review.
- [ ] Check all four CI jobs for the exact commit to tag, including the Linux wheel install.
- [ ] Confirm the tag matches `python3.11 scripts/version.py` and review draft assets using the [maintainer guide](MAINTAINER.md).
- [ ] Obtain owner approval before publishing any release.
