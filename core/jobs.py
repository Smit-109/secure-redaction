"""End-to-end redaction job pipeline with fail-closed verification and atomic release."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.errors import ErrorCode, RedactionError
from core.ingest import DocumentInspection, inspect_document
from core.limits import DEFAULT_LIMITS, ResourceLimits
from core.plan import RedactionPlan, verify_plan_freshness
from core.receipt import build_public_receipt
from core.render import render_document_pages
from core.sanitize import build_sanitized_image, build_sanitized_raster_pdf
from core.storage import (
    atomic_promote,
    atomic_write_bytes,
    private_workdir,
    quarantine_copy,
    sha256_file,
    validate_input_file,
    validate_output_path,
)
from core.verify import VerificationReport, verify_sanitized_image, verify_sanitized_pdf


@dataclass(frozen=True)
class RedactionJobResult:
    output_path: Path
    receipt_path: Path | None
    receipt: dict[str, Any]
    verification: VerificationReport
    inspection: DocumentInspection


def execute_redaction_job(
    input_path: Path,
    plan: RedactionPlan,
    output_path: Path,
    *,
    receipt_path: Path | None = None,
    output_format: str | None = None,
    pad_px: int = 1,
    allow_unreviewed_suggestions: bool = False,
    allow_symlinks: bool = False,
    canaries: list[str] | None = None,
    coverage: dict[str, int] | None = None,
    signing_private_key_path: Path | None = None,
    limits: ResourceLimits = DEFAULT_LIMITS,
    dry_run: bool = False,
    allow_degraded_verifier: bool = False,
) -> RedactionJobResult:
    """Run full pipeline: inspect -> bind plan -> render -> burn -> reconstruct -> verify -> release."""
    if pad_px < 0 or pad_px > 64:
        raise RedactionError(ErrorCode.INVALID_PLAN, f"pad_px must be within [0, 64], got {pad_px}")
    validate_output_path(output_path)
    if receipt_path is not None:
        validate_output_path(receipt_path)

    inspection = inspect_document(input_path, limits=limits, allow_symlinks=allow_symlinks)
    accepted_masks = verify_plan_freshness(
        plan,
        inspection,
        allow_unreviewed_suggestions=allow_unreviewed_suggestions,
        limits=limits,
    )

    target_fmt = output_format or ("pdf" if inspection.source_format == "pdf" else inspection.source_format)
    if inspection.source_format == "pdf" and target_fmt != "pdf":
        raise RedactionError(
            ErrorCode.UNSUPPORTED_FORMAT,
            "PDF sources must export as sanitized PDF",
        )
    if inspection.source_format in ("png", "jpeg") and target_fmt not in ("pdf", "png", "jpeg"):
        raise RedactionError(ErrorCode.UNSUPPORTED_FORMAT, f"Unsupported output format: {target_fmt}")

    total_accepted = sum(len(v) for v in accepted_masks.values())

    if dry_run:
        dummy_ver = VerificationReport(
            passed=True, checks=[], poppler_available=False, disagreement_detected=False
        )
        return RedactionJobResult(
            output_path=output_path,
            receipt_path=receipt_path,
            receipt={
                "dry_run": True,
                "source_format": inspection.source_format,
                "page_count": inspection.page_count,
                "accepted_region_count": total_accepted,
            },
            verification=dummy_ver,
            inspection=inspection,
        )

    resolved_src = validate_input_file(
        input_path, max_bytes=limits.max_file_bytes, allow_symlinks=allow_symlinks
    )

    with private_workdir("sredact_job_") as workdir:
        q_ext = "pdf" if inspection.source_format == "pdf" else inspection.source_format
        q_src = quarantine_copy(resolved_src, workdir, f"source.{q_ext}")
        if sha256_file(q_src) != inspection.source_sha256:
            raise RedactionError(
                ErrorCode.STALE_PLAN,
                "Source file changed between inspection and quarantine copy",
            )
        pages_dir = workdir / "pages"
        rendered = render_document_pages(
            q_src,
            inspection.source_format,
            pages_dir,
            dpi=plan.render_dpi,
            limits=limits,
        )

        candidate_out = workdir / f"candidate.{target_fmt}"
        if target_fmt == "pdf":
            records = build_sanitized_raster_pdf(
                rendered,
                inspection.pages,
                accepted_masks,
                candidate_out,
                pad_px=pad_px,
                limits=limits,
            )
            verification = verify_sanitized_pdf(
                candidate_out,
                inspection.pages,
                records,
                dpi=plan.render_dpi,
                canaries=canaries,
                limits=limits,
                allow_degraded_verifier=allow_degraded_verifier,
            )
        else:
            rec = build_sanitized_image(
                rendered[0],
                accepted_masks.get(0, []),
                candidate_out,
                target_fmt,
                pad_px=pad_px,
            )
            verification = verify_sanitized_image(candidate_out, rec, target_fmt, canaries=canaries)

        # Fail closed BEFORE atomic promotion — partial/unverified output never touches destination
        verification.require_passed()

        receipt = build_public_receipt(
            output_path=candidate_out,
            output_format=target_fmt,
            page_count=inspection.page_count,
            redaction_region_count=total_accepted,
            policy_id=plan.policy_id,
            policy_version=plan.policy_version,
            verification=verification,
            coverage=coverage,
            signing_private_key_path=signing_private_key_path,
        )

        atomic_promote(candidate_out, output_path)
        if receipt_path is not None:
            atomic_write_bytes(receipt_path, json.dumps(receipt, indent=2).encode("utf-8"))

    return RedactionJobResult(
        output_path=output_path,
        receipt_path=receipt_path,
        receipt=receipt,
        verification=verification,
        inspection=inspection,
    )
