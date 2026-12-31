# Project Governance

- **Maintainers**: Maintain threat model invariants, verifier fail-closed guarantees, and license hygiene.
- **Security-Critical Review**: Any change touching `core/sanitize.py`, `core/verify.py`, `core/geometry.py`, `core/storage.py`, `core/api/`, or `server/` requires explicit reviewer sign-off and passing adversarial/mutation tests.
- **Public Releases**: Require passing CI, SBOM generation, independent human security review, and explicit owner authorization.
