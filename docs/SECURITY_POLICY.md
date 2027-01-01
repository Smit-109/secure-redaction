# Security Vulnerability Disclosure Policy

## Private Reporting
Do **not** open public GitHub issues for suspected redaction bypasses, parser escapes, or privilege escalation bugs.
Report privately via GitHub Private Vulnerability Reporting:
- https://github.com/Smit-109/secure-redaction/security/advisories/new

Include:
- Exact version / commit hash
- **Synthetic** minimal reproduction fixture (never send real confidential documents)
- Observed vs expected verification behavior

## Supported Versions & Patch Cadence
- Only the latest minor release receives security fixes once public releases begin.
- Dependency security updates are triaged via SBOM (`scripts/generate_sbom.py`), Dependabot, and lockfile checks.
