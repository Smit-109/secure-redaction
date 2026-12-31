# Security Vulnerability Disclosure Policy

## Private Reporting
Do **not** open public GitHub issues for suspected redaction bypasses, parser escapes, or privilege escalation bugs.
Send an encrypted or private report to `[MAINTAINER_SECURITY_CONTACT_PLACEHOLDER]` with:
- Exact version / commit hash
- **Synthetic** minimal reproduction fixture (never send real confidential documents)
- Observed vs expected verification behavior

## Supported Versions & Patch Cadence
- Only the latest minor release receives security fixes once public releases are authorized.
- Dependency security updates are triaged via SBOM (`scripts/generate_sbom.py`) and automated lockfile checks.
