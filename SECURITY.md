# Security Policy & Threat Model

## Reporting a Vulnerability
**Do not open a public GitHub issue for suspected redaction bypasses, parser escapes, or privilege escalation.**

Report security issues privately via GitHub Private Vulnerability Reporting:
- https://github.com/Smit-109/secure-redaction/security/advisories/new

Please include:
- Version or commit SHA
- **Synthetic** minimal reproduction fixture (never send real confidential documents)
- Expected fail-closed behavior vs observed output

## Security Invariants & Threat Model
- Never treat visual overlays, annotations, cropping, or encryption as redaction.
- Rebuild exported PDFs strictly from masked RGB24 pixels; prohibit source streams, incremental history (`%%EOF` > 1 / `/Prev`), embedded files, JavaScript, forms, annotations, hidden layers, metadata, and unexpected `/Resources` keys.
- Verify output structure, zero extracted text, and decoded pixel regions across independent parsers (`pypdf`, `pikepdf`, and Poppler CLI tools); fail closed on parser disagreement or missing verifier tools unless `--allow-degraded-verifier` is explicitly passed.
- Enforce symlink (`O_NOFOLLOW`/`lstat`) checks, private `0700` temp workspaces, isolated subprocess execution (`shell=False`), resource limits, and atomic `os.replace` export gated on verification.

See [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) and the original architecture threat specification in [docs/execution-pack/SECURITY.md](docs/execution-pack/SECURITY.md).
