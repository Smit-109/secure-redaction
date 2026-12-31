# Product requirements
R01 Import local PDF, identify format and limits, reject malformed/unsupported/encrypted files safely (password support later).
R02 Render pages with correct crop, rotation, zoom and coordinate transforms; manual rectangle selection, undo, page navigation and keyboard controls.
R03 Local text extraction and OCR suggestions; regex for emails, phone numbers and configured identifiers; confidence and coverage shown. Human review mandatory for interactive release.
R04 Redaction plans versioned and bound to source digest; stale plans invalidated; never modify original.
R05 Export a fresh PDF from sanitized pixels in high-assurance mode. Burn masks into pixels before encoding. Never embed original images, OCR text, source metadata or attachments. Preserve page size; disclose loss of selectable text/accessibility.
R06 Independent verifier checks output structure, allowed objects, decoded image regions, absence of forbidden structures and fixture canaries; fail closed. Verification is scoped, not proof that all sensitive content was identified.
R07 Show source/output preview, warnings and verification status; atomic export only after passing checks.
R08 Generate minimal receipt with output hash, policy/version, coverage, verifier version and checks. No original text, filenames, source hash or coordinates in public receipt by default; private audit optional.
R09 CLI batch mode with explicit policy, dry run, review manifest, machine-readable errors and nonzero exit on failure.
R10 Local storage lifecycle, configurable retention, cleanup on cancel/crash; no promise of secure erasure on SSD.
R11 Optional self-hosted team mode: RBAC, reviewer separation, tenant isolation, audit, quotas, backup/restore, OIDC; not in first vertical slice.
R12 Accessibility, localization, clear errors, dark/light theme, keyboard-first workflows.
